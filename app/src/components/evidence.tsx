// Server-rendered pieces for the sourced story (contract 2.6): the 8 sections, reconciliation notes, the event log,
// the cost lineage, crumbs and the corridor rollup. No hooks: usable from server pages and client islands alike.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {date as fmtDate, num, dots} from '@/i18n';
import {rich} from './rich';
import type {StorySection, StoryKey, StoryLine, Recon, EventRow, CostLog, CostRow, Src, RollupPart, Crumb} from '@/lib/model-extra';
import {Alert, Info, External, Check} from './icons';
import {corridorHref} from '@/lib/paths';
import {groupIndian} from '@/lib/format';
import {OpenOnHash} from './open-on-hash';

export const STORY_ORDER: StoryKey[] = ['what', 'where', 'status', 'when_ready', 'late', 'cost', 'happened', 'next'];

const srcLabel = (t: T, s: Src) => (s.kind && t.has('src.' + s.kind) && (!s.label || s.label === s.kind) ? t('src.' + s.kind) : s.label || (s.kind ? t('src.' + s.kind) : t('project.source')));

export const pubLabel = (t: T, s: Src) => srcLabel(t, s).replace(/ \((Ministry of|Prime Minister).*\)$/, '');
/** A quote is shown as its source wrote it: its language for the page (`lang`), Hindi when it is in Devanagari. */
export const quoteLang = (q: string | null | undefined) => (/[\u0900-\u097F]/.test(q ?? '') ? 'hi' : 'en');
/** a publisher's own name (not one of the site's words for a kind of source) is English, and marked so */
const ownName = (t: T, s: Src) => (srcLabel(t, s) === s.label ? 'en' : undefined);

/** A source as a labelled link ("DeshGujarat ↗"): the event log, where the publisher is the point. */
export function SrcLink({s, t}: {s: Src; t: T}) {
  const label = pubLabel(t, s);
  const title = dots(t, [s.title, s.date ? t('project.as_of', {date: fmtDate(t, s.date.slice(0, 10))}) : null]) || undefined;
  if (!s.url) return <span className="src" lang={ownName(t, s)}>{label}</span>;
  return (
    <a className="src" href={s.url} target="_blank" rel="noopener noreferrer" title={title}>
      <span lang={ownName(t, s)}>{label}</span>
      <External />
      <span className="sr-only">{t('a11y.external')}</span>
    </a>
  );
}

/**
 * A source as a small marker after the fact it backs: one click to the source; the publisher (and date) in its
 * tooltip and accessible name, which also says it opens in a new tab. No visible words.
 */
export function SrcMark({s, t}: {s: Src; t: T}) {
  const label = pubLabel(t, s);
  const when = s.date ? fmtDate(t, s.date.slice(0, 10)) : null;
  const name = when ? t('src.mark_dated', {label, date: when}) : t('src.mark', {label});
  if (!s.url)
    return (
      <span className="src-mark is-plain" title={name} role="note" aria-label={name}>
        <i aria-hidden="true" />
      </span>
    );
  return (
    <a className="src-mark" href={s.url} target="_blank" rel="noopener noreferrer" title={dots(t, [name, s.title])} aria-label={t('list.note', {text: name, note: t('a11y.external')})}>
      <External />
    </a>
  );
}

/** Source markers for one fact, up to `max`, then "+N" (phrasing content only: these sit inside paragraphs). */
export function SrcLinks({sources, t, max = 3, label = false}: {sources: Src[]; t: T; max?: number; label?: boolean}) {
  if (!sources?.length) return null;
  const seen = new Set<string>();
  const uniq = sources.filter((s) => {
    const k = (s.url ?? '') + '|' + (s.url ? '' : s.label);
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
  // named links: one per publisher ("DeshGujarat" twice in a row told a reader nothing); the rest are counted
  const byName = new Set<string>();
  const named = label ? uniq.filter((s) => (byName.has(pubLabel(t, s)) ? false : (byName.add(pubLabel(t, s)), true))) : uniq;
  const head = named.slice(0, max);
  const rest = uniq.length - head.length;
  return (
    <span className={label ? 'srcs' : 'marks'}>
      {head.map((s, i) => (label ? <SrcLink key={i} s={s} t={t} /> : <SrcMark key={i} s={s} t={t} />))}
      {rest > 0 ? <span className="src-more">{t('story.sources_more', {n: rest})}</span> : null}
    </span>
  );
}

function Line({l, t, first}: {l: StoryLine; t: T; first: boolean}) {
  const cls = (first ? 'answer' : 'sub') + (l.late ? ' is-late' : '') + (l.note ? ' is-note' : '') + (l.recon ? ' is-recon' : '');
  return (
    <p className={cls}>
      {l.late ? <Alert className="ln-icon" /> : null}
      <span>
        {t.msg(l.msg)} <SrcLinks sources={l.sources} t={t} />
      </span>
    </p>
  );
}

/**
 * The story card: 8 sections in the contract's order. `extras` adds a section's widgets (progress bar, timeline,
 * cost lineage, place links) under its sentences; `fallback` answers a gap from the app's own view (the seed's
 * richer record) before saying "No public record found yet".
 */
export function StorySections({
  sections,
  t,
  extras = {},
  fallback = {},
  headings = {},
  idPrefix = 's-',
}: {
  sections: StorySection[];
  t: T;
  extras?: Partial<Record<StoryKey, React.ReactNode>>;
  fallback?: Partial<Record<StoryKey, React.ReactNode>>;
  headings?: Partial<Record<StoryKey, string>>;
  idPrefix?: string;
}) {
  const by = new Map(sections.map((s) => [s.key, s]));
  return (
    <div className="story-card">
      {STORY_ORDER.map((k) => {
        const s = by.get(k) ?? {key: k, label: '', lines: [], held: 0, gap: true};
        const id = idPrefix + k;
        return (
          <section key={k} className="sec" aria-labelledby={id} data-story={k}>
            <h2 id={id}>{headings[k] ?? t('story.label.' + k)}</h2>
            {s.lines.length ? s.lines.map((l, i) => <Line key={i} l={l} t={t} first={i === 0} />) : fallback[k] ?? <p className="gap">{t('story.none')}</p>}
            {s.held ? (
              <p className="held">
                <Info />
                <a href="#s-events">{t('story.held', {n: s.held})}</a>
              </p>
            ) : null}
            {extras[k] ?? null}
          </section>
        );
      })}
    </div>
  );
}

/** Reconciliation notes: calm, but up front. Conflicts get their own heading; unverified ones say so. */
export function ReconNotes({items: all, t}: {items: Recon[]; t: T}) {
  // only notes resting on a verified event (the evidence gate); the rest live in the event log
  const items = (all ?? []).filter((r) => r.firm);
  if (!items.length) return null;
  const conflict = items.filter((r) => r.severity === 'conflict');
  const info = items.filter((r) => r.severity !== 'conflict');
  const block = (list: Recon[], kind: 'conflict' | 'info') =>
    list.length ? (
      <section className={'recon recon-' + kind} aria-labelledby={'recon-' + kind}>
        <h2 id={'recon-' + kind}>
          {kind === 'conflict' ? <Alert /> : <Info />}
          {t(kind === 'conflict' ? 'recon.title_conflict' : 'recon.title_info')}
        </h2>
        <ul>
          {list.map((r, i) => (
            <li key={i} data-firm={r.firm ? 'true' : 'false'}>
              <p>
                {t.msg(r.msg)} <SrcLinks sources={r.sources} t={t} />
              </p>
              <p className="recon-note">{t('recon.note')}</p>
            </li>
          ))}
        </ul>
      </section>
    ) : null;
  return (
    <>
      {block(conflict, 'conflict')}
      {block(info, 'info')}
    </>
  );
}

/**
 * Every sourced event, with the evidence gate's verdict; unverified ones are labelled and keep their source link. Cost
 * figures that did not pass the gate are listed here too (never in the cost section above).
 */
export function EventLog({events, t, id = 's-events', limit = 12, costs = [], collapsed = false}: {events: EventRow[]; t: T; id?: string; limit?: number; costs?: CostRow[]; collapsed?: boolean}) {
  const unverifiedCosts = costs.filter((c) => !c.firm);
  if (collapsed) {
    const firm = events.filter((e) => e.firm).length;
    return (
      <details className="sec ev-fold" id={id + '-wrap'}>
        <summary>
          <h2 id={id}>{t('events.title')}</h2>
          <span className="ev-count">{t('events.count', {n: events.length, firm})}</span>
        </summary>
        <span id="s-events" />
        <OpenOnHash id={id + '-wrap'} hash="#s-events" />
        <EventLogBody events={events} t={t} limit={limit} unverifiedCosts={unverifiedCosts} />
      </details>
    );
  }
  return (
    <section className="sec" aria-labelledby={id} id={id + '-wrap'}>
      <h2 id={id}>{t('events.title')}</h2>
      <span id="s-events" />
      <EventLogBody events={events} t={t} limit={limit} unverifiedCosts={unverifiedCosts} />
    </section>
  );
}

function EventLogBody({events, t, limit, unverifiedCosts}: {events: EventRow[]; t: T; limit: number; unverifiedCosts: CostRow[]}) {
  const row = (e: EventRow) => (
    <li key={e.id} data-firm={e.firm ? 'true' : 'false'}>
      <time dateTime={e.date ?? undefined}>{e.date ? fmtDate(t, e.date.slice(0, 10), e.precision === 'datetime' ? 'day' : e.precision) : ''}</time>
      <div>
        <p className="ev-title">
          {t.msg(e.title)}
          {e.date_kind !== 'actual' && !e.planned_title ? <span className="ev-kind">{t('list.dot')}{t('events.kind.' + e.date_kind)}</span> : null}
        </p>
        <p className="ev-meta">
          {e.firm ? (
            <span className="tag-firm">
              <Check />
              {t('events.why.' + (e.why ?? 'confidence'))}
            </span>
          ) : (
            <span className="tag-possible">{t('events.possible')}</span>
          )}
          {e.section ? <span>{t('events.section', {name: e.section})}</span> : null}
          {e.inherited ? <span>{t('events.inherited', {name: e.inherited})}</span> : null}
          <SrcLinks sources={e.sources} t={t} max={3} label />
        </p>
        {e.recon_note ? <p className="ev-recon">{t('events.recon_note', {text: t.msg(e.recon_note)})}</p> : null}
        {e.quote ? (
          <details className="ev-quote">
            <summary>{t('events.quote')}</summary>
            <blockquote lang={quoteLang(e.quote)}>“{e.quote.length > 420 ? e.quote.slice(0, 417) + '…' : e.quote}”</blockquote>
            {e.quote_verified === false ? <p className="ev-meta">{t('events.quote_unverified')}</p> : null}
          </details>
        ) : null}
      </div>
    </li>
  );
  return (
    <>
      {events.length ? (
        <>
          <p className="sub">{t('events.intro')}</p>
          <ul className="ev-list">{events.slice(0, limit).map(row)}</ul>
          {events.length > limit ? (
            <details className="ev-rest">
              <summary>{t('events.show_all', {n: events.length})}</summary>
              <ul className="ev-list">{events.slice(limit).map(row)}</ul>
            </details>
          ) : null}
        </>
      ) : (
        <p className="gap">{t('events.none')}</p>
      )}
      {unverifiedCosts.length ? (
        <>
          <h3 className="sec-h3">{t('events.costs_title')}</h3>
          <ul className="ev-list">
            {unverifiedCosts.map((c) => (
              <li key={c.id} data-firm="false">
                <time dateTime={c.as_of ?? undefined}>{c.as_of ? fmtDate(t, c.as_of) : ''}</time>
                <div>
                  <p className="ev-title">{crore(t, c.amount_cr)}</p>
                  <p className="ev-meta">
                    <span className="tag-possible">{t('events.possible')}</span>
                    <span>{t.has('costlog.basis.' + c.basis) ? t('costlog.basis.' + c.basis) : c.basis}</span>
                    <SrcLinks sources={c.sources} t={t} max={3} label />
                  </p>
                  {c.sources[0]?.quote ? (
                    <details className="ev-quote">
                      <summary>{t('events.quote')}</summary>
                      <blockquote lang={quoteLang(c.sources[0].quote)}>“{(c.sources[0].quote ?? '').slice(0, 400)}”</blockquote>
                    </details>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </>
  );
}

const crore = (t: T, cr: number): string => t('money.crore', {value: groupIndian(cr, cr >= 100 ? 0 : 2)});

/** Every cost figure on one ₹ scale, NHAI's first; differing bases are never called an overrun. */
export function CostLineage({log, t, showNote = true}: {log: CostLog; t: T; showNote?: boolean}) {
  // verified figures only (NHAI's own, curated, PIB naming the road); the rest are in the event log
  const rows = [...log.rows].filter((r) => r.firm).sort((a, b) => Number(b.registry) - Number(a.registry) || String(a.as_of ?? '').localeCompare(String(b.as_of ?? '')));
  const max = Math.max(...rows.map((r) => r.amount_cr || 0), 1);
  const reg = rows.find((r) => r.registry) ?? null;
  // comparable only when the backend says both figures state the same known basis and cover the same thing
  const sameAsReg = (r: (typeof rows)[number]) => {
    if (!reg || r === reg) return null;
    const c = log.compare.find((x) => r.ids.includes(x.a) && reg.ids.includes(x.b));
    if (c) return c.comparable;
    return false;
  };
  const verdict = showNote && !rows.some((r) => sameAsReg(r) === true) ? log.note : null;
  return (
    <figure className="cl">
      <figcaption>
        <h3>{t('costlog.title')}</h3>
        <p className="ct-basis">{t('costlog.intro')}</p>
      </figcaption>
      <ol className="cl-rows">
        {rows.map((r, i) => {
          const prev = i ? rows[i - 1] : null;
          const same = reg ? sameAsReg(r) : prev && prev.basis === r.basis && r.basis !== 'unknown' && !r.scope_note && !prev.scope_note;
          const lead = r.sources[0];
          const label = r.registry ? (r.packages && r.packages[1] > 1 ? t('costlog.registry_sum', {k: r.packages[0], n: r.packages[1]}) : t('costlog.registry')) : srcLabel(t, lead);
          return (
            <li key={r.id} data-firm={r.firm ? 'true' : 'false'}>
              {prev ? (
                <p className="ct-neq">
                  <b aria-hidden="true">{same ? '=' : '≠'}</b>
                  {reg ? (same ? t('costlog.eq_registry') : t('costlog.neq_registry')) : same ? t('costlog.eq') : t('costlog.neq')}
                </p>
              ) : null}
              <div className="ct-top">
                <span>
                  <span className="ct-kind">{label}</span>
                  <span className="ct-when">{t('list.dot')}{r.as_of ? fmtDate(t, r.as_of) : r.registry ? t('costlog.not_dated') : ''}</span>
                </span>
                <span className="ct-amt">{crore(t, r.amount_cr)}</span>
              </div>
              <div className="ct-track" aria-hidden="true">
                <div className={'ct-bar' + (r.basis === 'unknown' ? ' unknown' : '')} style={{width: Math.max(2, (r.amount_cr / max) * 100) + '%'}} />
              </div>
              <p className="ct-basis">
                {[t.has('costlog.kind.' + r.kind) && !r.registry ? t('costlog.kind.' + r.kind) : null, t.has('costlog.basis.' + r.basis) ? t('costlog.basis.' + r.basis) : r.basis].filter(Boolean).join(t('list.comma'))}
                {r.scope_note ? t('list.dot') + t('costlog.combined') : ''} <SrcLinks sources={r.sources.filter((s) => s.firm || !r.firm).slice(0, 1)} t={t} />
              </p>
              {r.note ? <p className="ct-basis">{t.msg(r.note)}</p> : null}
              {r.sources.length > 1 ? (
                <p className="ct-basis">
                  {rich(t, 'costlog.also', {list: <SrcLinks sources={r.sources.slice(1)} t={t} max={3} />})}
                </p>
              ) : null}
              {!r.firm ? <p className="ct-basis"><span className="tag-possible">{t('costlog.possible')}</span></p> : null}
              {lead?.quote && !r.registry ? (
                <details className="ev-quote">
                  <summary>{t('events.quote')}</summary>
                  <blockquote lang={quoteLang(lead.quote)}>“{lead.quote.length > 300 ? lead.quote.slice(0, 297) + '…' : lead.quote}”</blockquote>
                </details>
              ) : null}
            </li>
          );
        })}
      </ol>
      {verdict ? <p className="ct-verdict">{t.msg(verdict)}</p> : null}
    </figure>
  );
}

/** The late note of a roll-up part: "(all late)", "(3 late)". */
const rollupLate = (t: T, p: RollupPart) => (p.late === p.n ? t('corridor.all_late') : t('corridor.some_late', {n: p.late}));
/** One part of a corridor's roll-up as text: "6 being built (all late)" (`corridor.rollup_note` puts the note). */
export const rollupPartText = (t: T, p: RollupPart): string =>
  p.late ? t('corridor.rollup_note', {part: t('corridor.rollup.' + p.k, {n: num(p.n)}), note: rollupLate(t, p)}) : t('corridor.rollup.' + p.k, {n: num(p.n)});

/** "7 complete · 4 open to traffic · 6 under construction (all late) · 1 terminated" */
export function RollupLine({parts, other = 0, t}: {parts: RollupPart[]; other?: number; t: T}) {
  return (
    <span className="rollup">
      {parts.map((p, i) => (
        <span key={p.k} className={'ru ru-' + p.k + (p.late ? ' has-late' : '')}>
          {i ? <span className="ru-sep" aria-hidden="true">{t('list.dot')}</span> : null}
          {p.late
            ? rich(t, 'corridor.rollup_note', {note: <span className="ru-late">{rollupLate(t, p)}</span>}, {part: t('corridor.rollup.' + p.k, {n: num(p.n)})})
            : t('corridor.rollup.' + p.k, {n: num(p.n)})}
        </span>
      ))}
      {other ? <span className="ru ru-other">{t('list.dot')}{t('corridor.other', {n: other})}</span> : null}
    </span>
  );
}

/** Home › parent corridor › section › … */
/** `here`: the page you are on, as the last (unlinked) part of the trail. */
export function Crumbs({items, t, label, here}: {items: (Crumb & {href?: string})[]; t: T; label?: string; here?: string | null}) {
  return (
    <nav className="crumbs" aria-label={label ?? t('project.crumbs')}>
      <ol>
        <li>
          <Link prefetch={false} href="/">
            {t('nav.home')}
          </Link>
        </li>
        {items.map((c, i) => (
          <li key={i}>
            {c.page !== false ? (
              <Link prefetch={false} href={c.href ?? corridorHref(c.slug)}>
                {t.place(c.name)}
              </Link>
            ) : (
              <span title={t('corridor.not_in_preview')}>{t.place(c.name)}</span>
            )}
          </li>
        ))}
        {here ? (
          <li>
            <span aria-current="page">{t.place(here)}</span>
          </li>
        ) : null}
      </ol>
    </nav>
  );
}

/** A source's quoted words behind a disclosure, so anyone can check what a figure was read from. */
export function Quote({text, t, label}: {text: string | null | undefined; t: T; label?: string}) {
  if (!text) return null;
  return (
    <details className="ev-quote">
      <summary>{label ?? t('events.quote')}</summary>
      <blockquote lang={quoteLang(text)}>“{text.length > 420 ? text.slice(0, 417) + '…' : text}”</blockquote>
    </details>
  );
}
/** Metro / rail source objects -> the shared Src shape. */
export const mSrc = (t: T, s: {kind?: string | null; url: string | null; title?: string | null; date?: string | null; quote?: string | null} | null | undefined): Src[] =>
  s ? [{label: s.kind && t.has('src.' + s.kind) ? t('src.' + s.kind) : s.kind ?? t('project.source'), url: s.url, title: s.title ?? null, date: s.date ?? null, kind: s.kind ?? null, quote: s.quote ?? null}] : [];
