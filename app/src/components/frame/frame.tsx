// The one page frame every page type shares (styles: ./frame.css):
//
//   PageFrame            the top bar, <main>, the colophon strip: one SHEET (docs/redesign/shell.md). A page with the
//                        living map (a MapSlot or FrameMap anywhere in it) is a stage page: the map fills the window
//                        behind and the sheet floats over it (left on wide screens, rising over the map's band on
//                        phones); any other page is a reading page, a wider sheet over a survey-grid backdrop
//     PageHead           breadcrumb, title, the ONE-LINE ANSWER
//     KeyFacts           3–4 numbers, each with its source
//     …main content…     project pages: FrameMap + StepList (or Tally), then History + an aside (About)
//                        index pages: ListBar + one list at full width (rows: ./rows.tsx)
//     More               folded: cost comparison, tenders, notes, unverified matches, sources, tell-us
//     Actions            follow, share
//
// Server components, no hooks. Nothing here knows about highways, metro or rail: pages pass plain data in.
import './frame.css';
import type {T} from '@/i18n';
import type {Src, Crumb} from '@/lib/model-extra';
import type {StatusKey} from '@/lib/status';
import {SiteTop, SiteFooter, type HereProps} from '../chrome';
import {Crumbs, SrcLinks} from '../evidence';
import {StatusIcon} from '../icons';
import {ProgressBar} from '../ui';
import {OpenOnHash} from '../open-on-hash';
import {JsonLd} from '../json-ld';
import {Term} from '../term';
import Link from '../link';
import {ArrowRight} from '../icons';
import {FactsCount} from './facts-count';
import {rich} from '../rich';
import {isAdPage} from '@/lib/ads';
import {SUPPORT_ON} from '@/lib/support';

/** `ld`: the page's structured data (src/lib/seo.ts, pageLd). `here`: the page's English path and its language
 *  links (lib/lang-links.ts), for the language switcher and, in another language, the machine-translation notice. */
export function PageFrame({t, asOf, fixture, ld, here, children}: {t: T; asOf: string; fixture: boolean; ld?: unknown; here?: HereProps; children: React.ReactNode}) {
  return (
    <div className="frame">
      {ld ? <JsonLd data={ld} /> : null}
      <SiteTop t={t} here={here} />
      <main id="main" className="f-main">
        {children}
        {/* reading pages (the same list as the ads, src/lib/ads.ts) end with one line about supporting the site */}
        {SUPPORT_ON && here && isAdPage(here.path) ? (
          <p className="f-support" data-slot="support-line">
            {rich(t, 'support.line', {
              link: (
                <Link prefetch={false} href="/support/">
                  {t('support.link')}
                </Link>
              ),
            })}
          </p>
        ) : null}
      </main>
      <SiteFooter t={t} asOf={asOf} fixture={fixture} />
    </div>
  );
}

/** One part of the answer line; `tone: 'late'` is the only colour it may carry. */
export type AnswerPart = {text: string; tone?: 'late'};

/**
 * Breadcrumb, title and the one-line answer ("Being built · 2 yr late · ₹3,834 crore").
 * `here` names this page at the end of the breadcrumb (list pages: "Home › Highways").
 * `mark` is the page's sign (NH stone, metro roundel, rail mark); `status` picks the icon in front of the answer.
 */
export function PageHead({t, crumbs, here, mark, title, sub, answer, status, official}: {t: T; crumbs: (Crumb & {href?: string})[]; here?: string | null; mark?: React.ReactNode; title: string; sub?: string | null; answer: AnswerPart[]; status?: StatusKey; /** the official English name, when the title shows it translated (data contract 2.36) */ official?: string | null}) {
  return (
    <header className="f-head">
      <Crumbs items={crumbs} t={t} here={here} />
      <div className={'f-title' + (mark ? ' has-mark' : '') + (title.length > 64 ? ' is-long' : '')}>
        {mark}
        <div>
          <h1>{title}</h1>
          {official ? (
            <p className="f-official is-block" lang="en" dir="ltr" data-slot="official-name">
              {official}
            </p>
          ) : null}
          {sub ? <p className="f-sub">{sub}</p> : null}
        </div>
      </div>
      {answer.length ? (
        <p className="f-answer" data-s={status}>
          <span className="sr-only">{t('frame.answer_label')}: </span>
          {status ? <StatusIcon s={status} /> : null}
          <span>
            {answer.map((a, i) => (
              <span key={i}>
                <span className={a.tone === 'late' ? 'is-late' : undefined}>{a.text}</span>
                {i < answer.length - 1 ? (
                  <span className="f-dot" aria-hidden="true">
                    {'\u00a0· '}
                  </span>
                ) : null}
              </span>
            ))}
          </span>
        </p>
      ) : null}
    </header>
  );
}

/** The plain-language summary under the answer line: a few rule-made sentences from the page's own facts (src/lib/summary.ts). */
export function Summary({t, lines}: {t: T; lines: string[]}) {
  if (!lines.length) return null;
  return (
    <p className="f-summary" data-slot="summary" aria-label={t('summary.label')}>
      {lines.join(t('summary.join'))}
    </p>
  );
}

/** One muted line under the answer on index pages that have no key-fact tiles: where the counts come from, how fresh. */
export function AsOf({children}: {children: React.ReactNode}) {
  return (
    <p className="f-facts-src f-asof" data-slot="as-of">
      <span>{children}</span>
    </p>
  );
}

/** "Common questions": each answer is one sentence from the page's data, with its source. Open, not folded. */
export function Questions({t, items}: {t: T; items: {key: string; q: string; a: string; sources: Src[]}[]}) {
  if (!items.length) return null;
  return (
    <section className="f-sec f-faq" aria-labelledby="s-faq" data-slot="faq">
      <h2 id="s-faq">{t('faq.title')}</h2>
      <dl>
        {items.map((x) => (
          <div key={x.key} data-faq={x.key}>
            <dt>{x.q}</dt>
            <dd>
              <span data-faq-a>{x.a}</span>
              {x.sources.length ? (
                <span className="f-faq-src">
                  {' '}
                  {t('faq.source')}: <SrcLinks sources={x.sources} t={t} max={2} label />
                </span>
              ) : null}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** One key fact. `value: null` shows "Not known". `sources` are shown as named links under the note. */
export type KeyFact = {
  key: string;
  label: string;
  value: string | null;
  note?: string | null;
  /** a glossary key (src/i18n/en.json, glossary.*): the note becomes a word you can tap for its meaning */
  term?: string | null;
  tone?: 'late';
  bar?: {pct: number; s: StatusKey} | null;
  sources?: Src[];
};

/** `sources`: one shared source line under the row, for pages whose facts all come from the same place. */
export function KeyFacts({facts, t, sources}: {facts: KeyFact[]; t: T; sources?: Src[]}) {
  if (!facts.length) return null;
  // one source link per tile; a tile whose sources are the same as an earlier tile's shows none (the link is right there)
  const seen = new Set<string>();
  const srcKey = (s: Src[] | undefined) => (s ?? []).map((x) => x.url ?? x.label).sort().join('|');
  return (
    <>
    <dl className="f-facts" aria-label={t('frame.facts_label')} data-n={facts.length} data-count="">
      {facts.map((f) => {
        const k = srcKey(f.sources);
        const repeat = !!k && seen.has(k);
        if (k) seen.add(k);
        return (
          <div key={f.key} className="f-fact">
            <dt>{f.label}</dt>
            <dd>
              <span className={'f-val' + (f.value === null ? ' is-none' : '')}>{f.value ?? t('frame.not_known')}</span>
              {f.bar ? <ProgressBar pct={f.bar.pct} s={f.bar.s} label={t('a11y.progress', {pct: f.bar.pct.toFixed(0)})} /> : null}
              {f.note ? <span className={'f-note' + (f.tone === 'late' ? ' is-late' : '')}>{f.term ? <Term k={f.term}>{f.note}</Term> : f.note}</span> : null}
              {f.sources?.length && !repeat ? (
                <span className="f-src">
                  <SrcLinks sources={f.sources} t={t} max={1} label />
                </span>
              ) : null}
            </dd>
          </div>
        );
      })}
    </dl>
    <FactsCount />
    {sources?.length ? (
      <p className="f-facts-src">
        {t('frame.source')}: <SrcLinks sources={sources} t={t} max={4} label />
      </p>
    ) : null}
    </>
  );
}

/** A titled block of the main content. */
export function Section({id, title, children, className}: {id: string; title: string; children: React.ReactNode; className?: string}) {
  return (
    <section className={'f-sec' + (className ? ' ' + className : '')} aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  );
}

/** The bottom of the page: folded panels. Existing folds (event log, tell-us, analyst details) drop in as they are. */
export function More({t, children}: {t: T; children: React.ReactNode}) {
  return (
    <section className="f-more" aria-label={t('frame.more.title')}>
      {children}
    </section>
  );
}

/** One folded panel: a 52 px row with a title and a short count, closed by default (the chevron is drawn in CSS).
 * With an `id`, a link to #id on the page opens it. */
export function Fold({id, title, meta, children}: {id?: string; title: string; meta?: string | null; children: React.ReactNode}) {
  return (
    <details className="sec ev-fold" id={id}>
      <summary>
        <h2>{title}</h2>
        {meta ? <span className="ev-count">{meta}</span> : null}
      </summary>
      <div className="f-fold-body">{children}</div>
      {id ? <OpenOnHash id={id} hash={'#' + id} /> : null}
    </details>
  );
}

/** Follow / share, last on the page: one row of buttons (the heading is for screen readers; the buttons say it). */
export function Actions({t, children}: {t: T; children: React.ReactNode}) {
  return (
    <section className="f-actions" aria-labelledby="f-act-h">
      <h2 id="f-act-h" className="sr-only">
        {t('frame.actions')}
      </h2>
      <div className="f-actions-row">{children}</div>
    </section>
  );
}

/** The map slot of a project-type page: give it any of the map embeds (ProjectMap, OverlayMap). On the shell it is
 *  the stage: fixed behind the sheet (frame.css), its overlays over the part of the map left in view. */
export function FrameMap({label, children, tall}: {label: string; children: React.ReactNode; /** phones: a taller map (a line with many stations to name) */ tall?: boolean}) {
  return (
    <div className={'f-map proj-map' + (tall ? ' is-tall' : '')} role="group" aria-label={label}>
      {children}
    </div>
  );
}

/** A short count list beside the map on pages that hold many things (a corridor's packages, a city's lines). */
export type TallyItem = {key: string; label: React.ReactNode; value: string; note?: string | null; tone?: 'late'};
export function Tally({id, title, items, children}: {id: string; title: string; items: TallyItem[]; children?: React.ReactNode}) {
  if (!items.length && !children) return null;
  return (
    <section className="f-sec f-tally" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {items.length ? (
        <ul>
          {items.map((it) => (
            <li key={it.key}>
              <span className="f-tally-label">{it.label}</span>
              <b className="f-tally-val">{it.value}</b>
              {it.note ? <span className={'f-tally-note' + (it.tone === 'late' ? ' is-late' : '')}>{it.note}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {children}
    </section>
  );
}

/** The standing details in words: a short question or label, then the answer with its source. */
export type AboutRow = {key: string; label: string; body: React.ReactNode};
export function About({id, title, rows}: {id: string; title: string; rows: (AboutRow | null | false | undefined)[]}) {
  const list = rows.filter((r): r is AboutRow => !!r);
  if (!list.length) return null;
  return (
    <section className="f-sec f-about" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      <dl>
        {list.map((r) => (
          <div key={r.key}>
            <dt>{r.label}</dt>
            <dd>{r.body}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** Where to go from here, last in <main>: no page is a dead end. Two or three plain links, the likeliest first. */
export function NextSteps({t, items}: {t: T; items: ({href: string; label: string} | null | false | undefined)[]}) {
  const list = items.filter((x): x is {href: string; label: string} => !!x);
  if (!list.length) return null;
  return (
    <nav className="f-next" aria-label={t('frame.next_label')} data-slot="next-steps">
      <h2>{t('frame.next_title')}</h2>
      <ul>
        {list.map((x) => (
          <li key={x.href}>
            <Link className="go-link" href={x.href}>
              {x.label}
              <ArrowRight />
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
