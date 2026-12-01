// "Where it stands": a project's milestone steps (src/infra_tracker/milestones.py, docs/milestones.md), one line each:
// marker · step · date · figure · note · source. One step is marked: "Now" on the step under way, or "Next" on the
// first step a source says has not happened yet (never on a "Not known" step; the rule is milestones._badge).
// Server-rendered, no hooks: used by the rail (/r/), metro (/m/), highway (/p/) and corridor (/c/) pages, in the page
// frame's step slot beside the map. On a corridor the block is a roll-up: each step counted over its packages
// ("24 of 28 packages"); `children` then carries the one-line status count under the list.
// A step with no evidence and a step implied by a later one (done, no date) get no row: both are named once in a line
// under the list ("Done, date not published: …", "Not known: …"), so the list keeps only steps with something to say.
import type {T} from '@/i18n';
import {date, money, num} from '@/i18n';
import type {Milestones, MilestoneStep, MilestoneItem, Src, Msg} from '@/lib/model-extra';
import {SrcLinks} from '@/components/evidence';
import {Check, External} from '@/components/icons';
import {Term} from '@/components/term';
import styles from './where-it-stands.module.css';

/** The step's name: a mode's own wording first (metro "Central approval"), then the shared one, then the export's. */
export function stepLabel(t: T, mode: string, key: string, fallback?: Msg | string | null): string {
  if (t.has(`ms.${mode}.step.${key}`)) return t(`ms.${mode}.step.${key}`);
  if (t.has(`ms.step.${key}`)) return t(`ms.step.${key}`);
  return fallback ? t.msg(fallback) : key.replace(/_/g, ' ');
}

const dec = (n: number) => (Math.abs(n % 1) > 1e-9 ? 1 : 0);

function figureText(t: T, s: MilestoneStep): string | null {
  if (s.figure_text) return t.msg(s.figure_text);
  if (s.figure === null || s.figure === undefined) {
    if (s.count !== null && s.count !== undefined && (s.key === 'tenders' || s.key === 'awarded')) return t(s.key === 'tenders' ? 'ms.tenders_n' : 'ms.contracts_n', {n: s.count});
    return null;
  }
  const v = s.figure;
  if (s.unit === '%') return `${num(v, dec(v))}%`;
  if (s.unit === 'km') return t('rail.km', {km: num(v, dec(v))});
  if (s.unit === 'cr' || s.unit === 'crore') return money(t, v * 1e7, true);
  return s.unit ? `${num(v, dec(v))} ${s.unit}` : num(v, dec(v));
}

function sources(s: MilestoneStep, t: T): Src[] {
  if (!s.url) return []; // a derived step (tender links) has no page of its own: its items carry the links
  // the quote rides in the marker's tooltip (terse lines; the Sources list below the story keeps the full text)
  return [{label: s.source_label ? t.msg(s.source_label) : '', url: s.url, kind: s.source, date: s.basis === 'implied' ? null : s.date, title: s.quote ? `“${s.quote.length > 240 ? s.quote.slice(0, 237) + '…' : s.quote}”` : null}];
}

function Items({s, t, anchor}: {s: MilestoneStep; t: T; anchor?: string}) {
  const items = s.items ?? [];
  if (!items.length) return null;
  const href = (x: MilestoneItem) => x.url ?? (anchor ? '#' + anchor : null);
  return (
    <details className={styles.items}>
      <summary>{figureText(t, s) ? t('ms.show_list') : t(s.key === 'awarded' ? 'ms.contracts_n' : 'ms.tenders_n', {n: items.length})}</summary>
      <ul>
        {items.map((x, i) => {
          const h = href(x);
          const when = x.published_at ?? x.date;
          const meta = [
            x.contractor ?? null,
            when ? date(t, when.slice(0, 10)) : null,
            x.closing_at ? t('ms.closes', {date: date(t, x.closing_at.slice(0, 10))}) : null,
            x.value_cr !== null && x.value_cr !== undefined ? money(t, x.value_cr * 1e7, true) : t('ms.no_value'),
          ].filter(Boolean);
          return (
            <li key={x.tender_id ?? i}>
              {h ? (
                h.startsWith('#') ? (
                  <a href={h}>{x.title}</a>
                ) : (
                  <a href={h} target="_blank" rel="noopener noreferrer">
                    {x.title}
                    <External />
                    <span className="sr-only">{t('a11y.external')}</span>
                  </a>
                )
              ) : (
                x.title
              )}
              <span className={styles.itemMeta}>{t('list.dot')}{meta.join(t('list.dot'))}</span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

/** The step to mark and the word for it. Older exports carry no `badge`: then the old `next` step is used, "Now" when
 * it is under way, "Next" when it has not happened, and nothing when it is not known. */
export function stepBadge(ms: Milestones): {key: string; kind: 'now' | 'next'} | null {
  if (ms.badge !== undefined) return ms.badge;
  const s = ms.steps.find((x) => x.key === ms.next);
  return s && s.state === 'partial' ? {key: s.key, kind: 'now'} : s && s.state === 'not_yet' ? {key: s.key, kind: 'next'} : null;
}

function Step({s, t, mode, badge, anchors}: {s: MilestoneStep; t: T; mode: string; badge: 'now' | 'next' | null; anchors?: {tenders?: string; awarded?: string}}) {
  const label = stepLabel(t, mode, s.key, s.label);
  const state = t('ms.state.' + s.state);
  const implied = s.basis === 'implied' && s.implied_by ? t('ms.implied') : null;
  const fig = s.basis === 'implied' ? null : figureText(t, s);
  const when = s.basis === 'implied' || !s.date ? null : date(t, s.date);
  // one short line per state: a done step leads with its date; a step under way gives the figure, then how fresh it
  // is ("as of"); a step that has not happened shows only a planned date (the date of the source saying "not yet"
  // is in the source link, not on the line, where it read like the date the step happened)
  const time = when ? (
    <time key="d" dateTime={s.date ?? undefined}>
      {s.state === 'partial' ? t('frame.note.as_of', {date: when}) : s.date_kind === 'planned' ? t('ms.planned_for', {date: when}) : when}
    </time>
  ) : null;
  const bits: React.ReactNode[] = [];
  if (time && s.state === 'done') bits.push(time);
  if (time && s.state === 'not_yet' && s.date_kind === 'planned') bits.push(time);
  if (fig) bits.push(<span key="f">{fig}</span>);
  if (s.note && s.basis !== 'implied') bits.push(<span key="n">{t.msg(s.note)}</span>);
  if (time && s.state === 'partial') bits.push(time);
  const src = sources(s, t);
  const next = !!badge;
  return (
    <li className={styles.step} data-state={s.state} data-basis={s.basis} data-next={next ? 'true' : undefined} data-badge={badge ?? undefined} aria-current={next ? 'step' : undefined}>
      <span className={styles.mark} aria-hidden="true">
        {s.state === 'done' ? <Check /> : s.state === 'unknown' ? '?' : null}
      </span>
      <div className={styles.body}>
        <span className={styles.label}>{label}</span>
        {s.state === 'done' ? <span className="sr-only">: {state}</span> : <span className={styles.state}>{t('list.dot')}{state}</span>}
        {badge ? <span className={styles.next}>{t('ms.' + badge)}</span> : null}
        {bits.length ? (
          <span className={styles.meta}>
            {bits.map((b, i) => (
              <span key={i}>
                {t('list.dot')}
                {b}
              </span>
            ))}
          </span>
        ) : null}
        {implied ? <span className={styles.implied}>{t('list.dot')}<Term k="IMPLIED">{implied}</Term></span> : null} {src.length ? <SrcLinks sources={src} t={t} /> : null}
        {s.key === 'tenders' || s.key === 'awarded' ? <Items s={s} t={t} anchor={s.key === 'tenders' ? anchors?.tenders : anchors?.awarded} /> : null}
      </div>
    </li>
  );
}

/** Steps that say nothing on a line of their own: one with no evidence at all ("Not known"), and one that must have
 * happened but has no published date (implied by a later step, whose source covers it). They are named once, in a
 * line under the list, not given a row each. */
function folded(s: MilestoneStep): 'unknown' | 'implied' | null {
  if (s.state === 'unknown' && !s.date && s.figure == null && !s.figure_text && !s.items?.length) return 'unknown';
  if (s.state === 'done' && s.basis === 'implied' && !s.items?.length) return 'implied';
  return null;
}

/**
 * The tracker. `ms` is the card's `milestones` block (null / absent on older exports: renders nothing).
 * `anchors` are in-page section ids a tender / contract without its own link points to (e.g. {tenders: 's-tenders'}).
 * `children` render under the list (a corridor's status count).
 */
export function WhereItStands({ms, t, id = 's-stands', anchors, children}: {ms: Milestones | null | undefined; t: T; id?: string; anchors?: {tenders?: string; awarded?: string}; children?: React.ReactNode}) {
  if (!ms?.steps?.length) return null;
  const done = ms.steps.filter((s) => s.state === 'done').length;
  const badge = stepBadge(ms);
  const shown = ms.steps.filter((s) => !folded(s));
  const names = (kind: 'unknown' | 'implied') => ms.steps.filter((s) => folded(s) === kind).map((s) => stepLabel(t, ms.mode, s.key, s.label));
  const implied = names('implied');
  const unknown = names('unknown');
  return (
    <section className="f-sec f-stands" aria-labelledby={id} data-slot="where-it-stands">
      <h2 id={id}>{t('ms.title')}</h2>
      {shown.length ? (
        <ol className={styles.list} aria-label={t('ms.summary', {done, total: ms.steps.length, n: done})}>
          {shown.map((s) => (
            <Step key={s.key} s={s} t={t} mode={ms.mode} badge={badge?.key === s.key ? badge.kind : null} anchors={anchors} />
          ))}
        </ol>
      ) : null}
      {implied.length || unknown.length ? (
        <p className={styles.folded} data-slot="ms-folded">
          {implied.length ? <span data-fold="implied">{t('ms.folded_implied', {steps: implied.join(t('list.comma'))})}</span> : null}
          {unknown.length ? <span data-fold="unknown">{t('ms.folded_unknown', {steps: unknown.join(t('list.comma'))})}</span> : null}
        </p>
      ) : null}
      {children}
    </section>
  );
}
