// "Where it stands": the stages a project goes through, each done / next / not yet / not known.
//
// FALLBACK. Highway and corridor pages show the backend's milestone block with <WhereItStands> (contract 2.16,
// src/components/rail/where-it-stands.tsx). This list is only used when a card has no `milestones` (fixtures, an
// older export): the page then builds `steps` from the fields it has (src/components/project/frame-data.tsx,
// projectSteps). One tracker per page: never both.
import type {T} from '@/i18n';
import {date as fmtDate} from '@/i18n';
import type {Src} from '@/lib/model-extra';
import {SrcLinks} from '../evidence';
import {Check} from '../icons';

export type StepState = 'done' | 'next' | 'todo' | 'unknown';
export type Step = {
  key: string;
  label: string;
  state: StepState;
  /** ISO date (YYYY, YYYY-MM or YYYY-MM-DD) */
  date?: string | null;
  /** one short figure in plain words: "₹1,465 crore", "78.7% built" */
  figure?: string | null;
  source?: Src[] | null;
};

/** a done step with no date or figure: its source mark sits beside the label */
const bare = (s: Step) => !s.date && !s.figure && s.state === 'done';

export function StepList({steps, t, id = 'f-steps-h'}: {steps: Step[]; t: T; id?: string}) {
  if (!steps.length) return null;
  return (
    <section className="f-sec f-steps" aria-labelledby={id} data-slot="where-it-stands">
      <h2 id={id}>{t('frame.steps.title')}</h2>
      <ol>
        {steps.map((s) => (
          <li key={s.key} data-state={s.state}>
            <span className="f-step-mark" aria-hidden="true">
              {s.state === 'done' ? <Check /> : s.state === 'unknown' ? '?' : null}
            </span>
            <div>
              <p className="f-step-label">
                {s.label}
                {s.state === 'next' ? <span className="f-step-next">{t('frame.steps.state.next')}</span> : <span className="sr-only">{t('list.dot')}{t('frame.steps.state.' + s.state)}</span>}
                {bare(s) && s.source?.length ? <> <SrcLinks sources={s.source} t={t} max={2} /></> : null}
              </p>
              <p className="f-step-meta">
                {s.date ? <time dateTime={s.date}>{fmtDate(t, s.date)}</time> : s.state === 'unknown' ? <span>{t('frame.steps.state.unknown')}</span> : s.state === 'todo' && !s.figure ? <span>{t('frame.steps.state.todo')}</span> : null}
                {s.figure ? <span className="f-step-fig">{s.figure}</span> : null}
                {!bare(s) && s.source?.length ? <SrcLinks sources={s.source} t={t} max={2} /> : null}
              </p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
