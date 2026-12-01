// The count tiles on /metro/, /rail/ and the metro city pages, as the frame's KeyFacts draws them (frame.css classes),
// with each number ticking up once when seen (./reveal.tsx CountUp: mid and high tiers; the number is in the HTML).
import type {T} from '@/i18n';
import type {Src} from '@/lib/model-extra';
import {SrcLinks} from '@/components/evidence';
import {CountUp} from './reveal';

export type HubFact = {key: string; label: string; n: number | null; decimals?: number; unit?: string | null; note?: string | null; tone?: 'late'};

export function HubFacts({facts, t, sources}: {facts: HubFact[]; t: T; sources?: Src[]}) {
  return (
    <>
      <dl className="f-facts w2t-facts" aria-label={t('frame.facts_label')} data-n={facts.length}>
        {facts.map((f) => (
          <div key={f.key} className="f-fact" data-tone={f.tone}>
            <dt>{f.label}</dt>
            <dd>
              <span className={'f-val' + (f.n === null ? ' is-none' : '')}>
                {f.n === null ? t('frame.not_known') : f.unit ? t(f.unit, {km: '\u0000'}).split('\u0000')[0] : null}
                {f.n === null ? null : <CountUp value={f.n} decimals={f.decimals ?? 0} />}
                {f.n !== null && f.unit ? t(f.unit, {km: '\u0000'}).split('\u0000')[1] ?? '' : null}
              </span>
              {f.note ? <span className={'f-note' + (f.tone === 'late' ? ' is-late' : '')}>{f.note}</span> : null}
            </dd>
          </div>
        ))}
      </dl>
      {sources?.length ? (
        <p className="f-facts-src">
          {t('frame.source')}: <SrcLinks sources={sources} t={t} max={4} label />
        </p>
      ) : null}
    </>
  );
}
