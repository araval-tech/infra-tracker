// "Along the line" on a metro line page: what is open, being built or not confirmed, end to end, on the official
// figures (the metro pipeline's open km and length, with the source of the status), then the sections opened with
// their dates and sources. The bar is drawn to scale only when both figures are published; otherwise it says so
// ("not to scale"). Lateness is a badge in words with its icon, never colour alone. Server-rendered; the bar fills
// and the rows arrive once as the block comes into view (./reveal.tsx, transit.css).
import type {T} from '@/i18n';
import {date, num} from '@/i18n';
import type {MetroLine} from '@/lib/model-extra';
import {SrcLinks, mSrc} from '@/components/evidence';
import {StatusIcon} from '@/components/icons';
import {MetroChip} from '@/components/ui';
import {Reveal} from './reveal';

const kmText = (t: T, n: number, about = false) => t(about ? 'frame.list.km_about' : 'frame.list.km', {km: num(n, n % 1 ? 1 : 0)});

export function AlongLine({l, t, fast = false}: {l: MetroLine; t: T; fast?: boolean}) {
  const f = l.facts;
  const st = l.status.key;
  const open = f.open_km;
  const total = f.length_km;
  const colour = fast ? 'var(--fast)' : l.colour ?? 'var(--metro-neutral)';
  // the bar: open (solid), being built (dashed), not confirmed (dotted); to scale only with both official figures
  let mode: 'scale' | 'full' | 'build' | 'plan' | 'unk' | 'partial' = 'unk';
  let share = 0;
  if (st === 'fully_open') mode = 'full';
  else if (st === 'partly_open' && open !== null && total && open <= total) (mode = 'scale'), (share = Math.max(0.02, Math.min(0.98, open / total)));
  else if (st === 'partly_open') mode = 'partial';
  else if (st === 'under_construction') mode = 'build';
  else if (st === 'approved_not_started' || st === 'awaiting_approval' || st === 'on_hold') mode = 'plan';
  const src = mSrc(t, l.status.src);
  const late = l.status.late && l.status.late_by ? t.msg(l.status.late_by) : null;
  const ends = f.termini.length === 2 ? f.termini : null;
  // what the bar's parts say, each with its figure
  const openLabel =
    mode === 'scale' || mode === 'partial'
      ? open !== null
        ? t('w2t.along.open_km', {km: kmText(t, open, f.open_tier === 'news')})
        : t('w2t.along.open_some')
      : mode === 'full'
        ? open !== null || total
          ? t('w2t.along.open_all_km', {km: kmText(t, (open ?? total)!, open !== null && f.open_tier === 'news')})
          : t('w2t.along.open_all')
        : null;
  const restLabel =
    mode === 'scale'
      ? t('w2t.along.rest_km', {km: kmText(t, Math.round((total! - open!) * 100) / 100)})
      : mode === 'partial'
        ? t('w2t.along.rest_unknown')
        : mode === 'build'
          ? total
            ? t('w2t.along.build_km', {km: kmText(t, total)})
            : t('metro.status.under_construction')
          : mode === 'plan'
            ? t('metro.status.' + st)
            : mode === 'unk'
              ? t('metro.status.not_confirmed')
              : null;
  const sections = l.sections.filter((x) => x.date || x.fy);
  return (
    <Reveal as="section" className="f-sec w2t-along" id="s-along">
      <div className="w2t-along-head">
        <h2 id="s-along-h">{t('w2t.along.title')}</h2>
        <span className="w2t-along-chips">
          <MetroChip status={st} late={l.status.late} t={t} />
          {late ? (
            <span className="w2t-late" title={l.status.late_text ? t.msg(l.status.late_text) : undefined}>
              <StatusIcon s="uc_late" />
              {late}
            </span>
          ) : null}
        </span>
      </div>
      <div className="w2t-strip" data-mode={mode} style={{'--lc': colour, '--share': share} as React.CSSProperties}>
        {ends ? (
          <p className="w2t-ends" aria-hidden="true">
            <span>{ends[0]}</span>
            <span>{ends[1]}</span>
          </p>
        ) : null}
        <div className="w2t-bar" role="img" aria-label={[openLabel, restLabel].filter(Boolean).join(t('list.dot'))}>
          {mode === 'scale' || mode === 'partial' || mode === 'full' ? <span className="w2t-bar-open w2t-a" /> : null}
          {mode !== 'full' ? <span className={'w2t-bar-rest w2t-a' + (mode === 'unk' ? ' is-unk' : mode === 'plan' ? ' is-plan' : '')} /> : null}
          {mode === 'partial' ? <span className="w2t-bar-break" aria-hidden="true" /> : null}
        </div>
        <p className="w2t-bar-labels">
          {openLabel ? <span className="w2t-lab-open">{openLabel}</span> : null}
          {restLabel ? <span className="w2t-lab-rest">{restLabel}</span> : null}
        </p>
        <p className="w2t-bar-src">
          {mode === 'scale' ? t('w2t.along.of_total', {km: kmText(t, total!)}) : mode === 'partial' ? t('w2t.along.not_to_scale') : null}
          {mode === 'scale' || mode === 'partial' ? t('list.dot') : null}
          {l.status.src?.date ? t('frame.note.as_of', {date: date(t, l.status.src.date.slice(0, 10))}) : null} <SrcLinks sources={src} t={t} />
        </p>
      </div>
      {sections.length ? (
        <>
          <h3 className="w2t-sub">{t('metro.s.sections')}</h3>
          <ol className="w2t-ledger" id="s-sections">
            {sections.map((x, i) => (
              <li key={i} className="w2t-a" style={{'--i': i} as React.CSSProperties}>
                <time dateTime={x.date ?? undefined}>{x.date ? date(t, x.date) : 'FY ' + x.fy}</time>
                <span className="w2t-ledger-what">
                  {[x.from, x.to].filter(Boolean).join(' – ') || t('metro.section_unnamed')}
                  {x.km ? <span className="w2t-ledger-fig">{kmText(t, x.km)}</span> : null} <SrcLinks sources={mSrc(t, x.src)} t={t} />
                </span>
              </li>
            ))}
          </ol>
        </>
      ) : null}
    </Reveal>
  );
}
