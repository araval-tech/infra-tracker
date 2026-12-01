'use client';
// How the cost figures moved, on one shared ₹ scale. Solid bar = what it covers is stated;
// hollow bar = basis not stated. Between figures we say whether they can be compared at all.
import {LazyMotion, m, useReducedMotion} from 'motion/react';
const loadFeatures = () => import('../motion-features').then((m) => m.default);
import type {CostStep, SourceRef} from '@/lib/model';
import {useT} from '../i18n-client';
import {money, date} from '@/i18n';
import {SourceLink} from '../ui';
import {useReveal} from '../use-reveal';

const EASE = [0.16, 1, 0.3, 1] as const;

export function CostTrail({trail, sources}: {trail: CostStep[]; sources: Record<string, SourceRef>}) {
  const t = useT();
  const reduced = !!useReducedMotion();
  const [ref, state] = useReveal<HTMLDivElement>(reduced, 0.4);
  const max = Math.max(...trail.map((s) => s.amount_inr ?? 0));
  return (
    <LazyMotion features={loadFeatures}>
      <figure style={{margin: 0}}>
        <figcaption className="sr-only">{t('project.cost_trail')}</figcaption>
        <h3 style={{fontSize: 15, marginTop: 6}}>{t('project.cost_trail')}</h3>
        <m.div ref={ref} className="ct" initial={false} animate={state}>
          {trail.map((s, i) => {
            const w = s.amount_inr && max ? (s.amount_inr / max) * 100 : 0;
            const known = s.basis && s.basis !== 'unknown';
            const prev = i > 0 ? trail[i - 1] : null;
            return (
              <div key={i}>
                {prev ? (
                  <p className="ct-neq">
                    <b aria-hidden="true">{s.comparable_to_previous ? '=' : '≠'}</b>
                    {s.comparable_to_previous ? t('cost.same_basis') : t('cost.not_like_for_like')}
                  </p>
                ) : null}
                <div className="ct-row">
                  <div className="ct-top">
                    <span>
                      <span className="ct-kind">{t('cost.kind.' + s.key, {agency: s.agency ?? 'NHAI'})}</span>
                      {s.as_of ? <span className="ct-when">{t('list.dot')}{date(t, s.as_of)}</span> : null}
                    </span>
                    <span className="ct-amt">{money(t, s.amount_inr)}</span>
                  </div>
                  <div className="ct-track" aria-hidden="true">
                    <m.div
                      className={'ct-bar' + (known ? '' : ' unknown')}
                      style={{width: w + '%', display: s.parts?.length ? 'flex' : undefined, gap: 2, background: s.parts?.length ? 'transparent' : undefined}}
                      variants={{hidden: {scaleX: 0, transition: {duration: 0}}, show: {scaleX: 1, transition: {duration: reduced ? 0 : 0.7, delay: reduced ? 0 : 0.15 + i * 0.18, ease: EASE}}}}
                    >
                      {s.parts?.length && s.amount_inr ? (
                        <>
                          {s.parts.map((p, k) => (
                            <span key={k} title={t('cost.part.' + p.key)} style={{flex: `0 0 calc(${(p.amount_inr / s.amount_inr!) * 100}% - 2px)`, background: k === 0 ? 'var(--ink-2)' : 'var(--done)', borderRadius: k === 0 ? '0' : '0'}} />
                          ))}
                          <span style={{flex: 1, background: 'var(--line-strong)', borderRadius: '0 4px 4px 0'}} />
                        </>
                      ) : null}
                    </m.div>
                  </div>
                  <p className="ct-basis">
                    {s.parts?.length
                      ? t('cost.basis_parts', {basis: t('cost.basis.' + (s.basis ?? 'unknown')), parts: s.parts.map((p) => t('cost.part_amount', {part: t('cost.part.' + p.key), amount: money(t, p.amount_inr)})).join(t('list.comma'))})
                      : t('cost.basis.' + (s.basis ?? 'unknown'))}
                    {s.is_estimate ? t('list.dot') + t('cost.estimate') : ''} {s.source ? <SourceLink src={sources[s.source]} t={t} compact /> : null}
                  </p>
                  {s.also_nhai ? <p className="ct-basis">{t('cost.also_nhai')}</p> : null}
                </div>
              </div>
            );
          })}
          <p className="ct-basis">{t('cost.missing_award')}</p>
        </m.div>
      </figure>
    </LazyMotion>
  );
}
