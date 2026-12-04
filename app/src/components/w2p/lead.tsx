// The project page's lead (wave 2): what was reported, what was observed, what is promised, and the last change on
// record, in that order. The tiles are the page's key facts (components/project/frame-data.tsx: projectKeyFacts), so
// every value and source is the one the page has always shown; this only groups them and says plainly when a date is
// missing ("no information") as against a confirmed delay. Same markup as the frame's KeyFacts (dl.f-facts >
// .f-fact) so the audits and the language switch find them. No hooks.
import type {T} from '@/i18n';
import {date} from '@/i18n';
import type {Src} from '@/lib/model-extra';
import type {KeyFact} from '../frame/frame';
import {SrcLinks} from '../evidence';
import {ProgressBar} from '../ui';
import {Term} from '../term';
import {StatusIcon} from '../icons';
import type {StatusKey} from '@/lib/status';

type Group = 'reported' | 'observed' | 'target' | 'money';
const groupOf = (f: KeyFact): Group => (f.key.startsWith('status') ? 'reported' : f.key === 'work' ? 'observed' : f.key === 'cost' ? 'money' : 'target');

export function LeadFacts({facts, t, status, opened, noDate, delay, last}: {
  facts: KeyFact[];
  t: T;
  status: StatusKey;
  /** the date tile is a verified opening (observed), not a target */
  opened: boolean;
  /** no completion date published (and no opening): say it is not evidence of a delay */
  noDate: boolean;
  /** a confirmed delay in words ("Still being built 2 yr 1 mo after its scheduled date"), else null */
  delay: string | null;
  /** the newest dated change on record, linking its receipt or its source */
  last: {date: string; text: string; href: string | null; src: Src[]} | null;
}) {
  const seen = new Set<string>();
  const srcKey = (s: Src[] | undefined) => (s ?? []).map((x) => x.url ?? x.label).sort().join('|');
  return (
    <section className="w2-lead" aria-labelledby="w2-lead-h" data-slot="lead">
      <h2 id="w2-lead-h" className="sr-only">
        {t('w2p.lead.title')}
      </h2>
      <dl className="f-facts w2-facts" aria-label={t('frame.facts_label')} data-n={facts.length}>
        {facts.map((f) => {
          const k = srcKey(f.sources);
          const repeat = !!k && seen.has(k);
          if (k) seen.add(k);
          const g: Group = f.key === 'date' ? (opened ? 'observed' : 'target') : groupOf(f);
          const late = f.tone === 'late';
          // a confirmed delay says so in words (being built, past the date); the tile's own note otherwise
          const note = f.key === 'date' && delay ? delay : f.note;
          return (
            <div key={f.key} className="f-fact" data-group={g} data-key={f.key}>
              <p className="lm-tag w2-group" aria-hidden="true">
                {t('w2p.lead.' + g)}
              </p>
              <dt>{f.label}</dt>
              <dd>
                <span className={'f-val' + (f.value === null ? ' is-none' : '')}>
                  {f.key === 'status' ? <StatusIcon s={status} className="w2-val-icon" /> : null}
                  {f.value ?? t('frame.not_known')}
                </span>
                {f.bar ? <ProgressBar pct={f.bar.pct} s={f.bar.s} label={t('a11y.progress', {pct: f.bar.pct.toFixed(0)})} /> : null}
                {note ? (
                  <span className={'f-note' + (late ? ' is-late' : '')}>
                    {late ? <StatusIcon s="uc_late" className="w2-note-icon" /> : null}
                    {f.term ? <Term k={f.term}>{note}</Term> : note}
                  </span>
                ) : null}
                {f.key === 'date' && noDate ? <span className="f-note w2-nodate">{t('w2p.lead.no_date')}</span> : null}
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
      {last ? (
        <p className="w2-last" data-slot="last-change">
          <span className="lm-tag">{t('w2p.lead.last')}</span>{' '}
          <time dateTime={last.date}>{date(t, last.date)}</time>
          {t('list.dot')}
          {last.href ? <a href={last.href}>{last.text}</a> : <span>{last.text}</span>} {last.src.length ? <SrcLinks sources={last.src} t={t} max={1} /> : null}
        </p>
      ) : null}
    </section>
  );
}
