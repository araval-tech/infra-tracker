'use client';
// The project's milestones as a road running down the page: solid behind "today", dashed ahead of it,
// with the late gap called out in red. Draws in once when it scrolls into view.
import {LazyMotion, m, useReducedMotion} from 'motion/react';
const loadFeatures = () => import('../motion-features').then((m) => m.default);
import type {TimelineItem} from '@/lib/model';
import {useT} from '../i18n-client';
import {date, duration} from '@/i18n';
import {fmtParamsClient} from './params';
import {Alert} from '../icons';
import {useReveal} from '../use-reveal';
import {SrcLinks} from '../evidence';

const EASE = [0.16, 1, 0.3, 1] as const;

/** `late`: the red gap after the scheduled date, to today (still being built) or to the first opening (`gapKey`). */
/** `gapText: false`: the page's verdict already says how late; the red dot marks the date without repeating it */
export function Timeline({items, late, asOf, gapKey = 'timeline.late_gap', gapText = true}: {items: TimelineItem[]; late: {since: string; as_of: string} | null; asOf: string; gapKey?: string; gapText?: boolean}) {
  const t = useT();
  const reduced = !!useReducedMotion();
  const [ref, state] = useReveal<HTMLDivElement>(reduced);
  const nowIdx = Math.max(0, items.findIndex((i) => i.kind === 'now'));
  const donePct = items.length > 1 ? ((nowIdx + 0.5) / items.length) * 100 : 50;
  return (
    <LazyMotion features={loadFeatures}>
      <div aria-label={t('project.timeline')} role="group">
        <m.div ref={ref} className="tl" initial={false} animate={state}>
          <div className="tl-road" aria-hidden="true">
            <m.span
              className="done"
              style={{height: donePct + '%'}}
              variants={{hidden: {scaleY: 0, transition: {duration: 0}}, show: {scaleY: 1, transition: {duration: reduced ? 0 : 0.9, ease: EASE}}}}
            />
            <span className="todo" style={{top: donePct + '%'}} />
          </div>
          <ol className="tl-list">
          {items.map((it, i) => {
            const isLateMarker = late && it.kind === 'planned' && (it.key === 'planned_finish' || it.key === 'planned_finish_was') && it.date === late.since;
            return (
              <m.li
                key={i}
                className="tl-item"
                data-k={isLateMarker ? 'late' : it.kind}
                variants={{
                  hidden: {opacity: 0, x: -8, transition: {duration: 0}},
                  show: {opacity: 1, x: 0, transition: {duration: reduced ? 0 : 0.35, delay: reduced ? 0 : 0.1 + i * 0.09, ease: EASE}},
                }}
              >
                <span className="tl-dot" aria-hidden="true">
                  <i />
                </span>
                <div>
                  <div className="tl-when">
                    <time dateTime={it.date}>{date(t, it.date, it.precision)}</time>
                    <span className="sr-only">{t('list.dot')}{t('project.date_kind.' + (it.kind === 'now' ? 'actual' : it.kind === 'floor' ? 'planned' : it.kind))}</span>
                  </div>
                  <div className="tl-what">
                    {it.msg ? t.msg(it.msg) : t('timeline.' + it.key, fmtParamsClient(t, it.params))} {it.srcs?.length ? <SrcLinks sources={it.srcs} t={t} /> : null}
                  </div>
                </div>
                {isLateMarker && late && gapText ? (
                  <p className="tl-gap" style={{gridColumn: '1 / -1', margin: '4px 0 0 40px'}}>
                    <Alert />
                    {t(gapKey, {duration: duration(t, late.since, late.as_of, 'short', gapKey !== 'timeline.late_gap')})}
                  </p>
                ) : null}
              </m.li>
            );
          })}
          </ol>
        </m.div>
        <div className="tl-legend" aria-hidden="true">
          <span>
            <i style={{background: 'var(--ink-2)'}} />
            {t('timeline.legend.actual')}
          </span>
          <span>
            <i style={{background: 'var(--ground)', boxShadow: '0 0 0 1.5px var(--line-strong)'}} />
            {t('timeline.legend.planned')}
          </span>
          <span>
            <i style={{background: 'var(--cap)', borderRadius: '6px 6px 2px 2px', boxShadow: '0 0 0 1.5px var(--ink)'}} />
            {t('timeline.legend.now')}
          </span>
        </div>
      </div>
    </LazyMotion>
  );
}
