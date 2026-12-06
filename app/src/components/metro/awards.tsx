// Contracts a metro corporation's awarded-tenders page lists (contract 2.9, metro.awards / metro/awards.json):
// one line per award (date, contractor, what, value when published) with one source marker; the latest `shown`
// are visible, the rest fold. Server-rendered, no hooks.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {date, money} from '@/i18n';
import {SrcLinks, mSrc} from '@/components/evidence';
import type {MetroAward} from '@/lib/model-extra';
import {metroHref} from '@/lib/paths';

type LineRef = {name: string; page: boolean};

/** the work, cut to one or two lines on a phone (the full text is in the tooltip) */
export const WHAT_MAX = 110;
export function shortWhat(s: string) {
  if (s.length <= WHAT_MAX) return s;
  const cut = s.lastIndexOf(' ', WHAT_MAX - 1);
  return s.slice(0, cut > 60 ? cut : WHAT_MAX - 1).replace(/[\s,;:(–—-]+$/, '') + '…';
}

function Row({a, t, line}: {a: MetroAward; t: T; line?: LineRef | null}) {
  const gst = a.incl_gst === true ? ' ' + t('metro.award_gst_incl') : a.incl_gst === false ? ' ' + t('metro.award_gst_excl') : '';
  return (
    <li>
      <time dateTime={a.date ?? undefined} title={a.date_kind ?? undefined}>
        {a.date ? date(t, a.date) : '—'}
      </time>
      <p>
        <span className="aw-who" lang="en">
          {a.contractor}
        </span>
        {a.what ? (
          <>
            {t('list.dot')}
            {/* the work in the page's language (contract 2.36), the corporation's own words under it */}
            <span title={t.named(a.what).length > WHAT_MAX || t.official(a.what) ? a.what : undefined}>{shortWhat(t.named(a.what))}</span>
            {t.official(a.what) ? (
              <span className="aw-official f-official is-block" lang="en" dir="ltr" data-slot="official-name">
                {shortWhat(a.what)}
              </span>
            ) : null}
          </>
        ) : null}
        {a.value_inr ? (
          <>
            {t('list.dot')}
            <span className="aw-val" title={a.basis ?? undefined}>
              {money(t, a.value_inr, true) + gst}
            </span>
          </>
        ) : null}
        {line && a.line ? (
          <>
            {t('list.dot')}
            {line.page ? (
              <Link prefetch={false} href={metroHref(a.line)}>
                {t.named(line.name)}
              </Link>
            ) : (
              t.named(line.name)
            )}
          </>
        ) : null}{' '}
        <SrcLinks sources={mSrc(t, a.src)} t={t} />
      </p>
    </li>
  );
}

export function AwardList({rows, t, shown = 5, lines}: {rows: MetroAward[]; t: T; shown?: number; lines?: Record<string, LineRef>}) {
  if (!rows.length) return null;
  const head = rows.slice(0, shown);
  const rest = rows.slice(shown);
  return (
    <>
      <ul className="story-list aw-list">
        {head.map((a) => (
          <Row key={a.id} a={a} t={t} line={lines && a.line ? lines[a.line] : null} />
        ))}
      </ul>
      {rest.length ? (
        <details className="aw-more">
          <summary>{t('metro.awards_all', {n: rows.length})}</summary>
          <ul className="story-list aw-list">
            {rest.map((a) => (
              <Row key={a.id} a={a} t={t} line={lines && a.line ? lines[a.line] : null} />
            ))}
          </ul>
        </details>
      ) : null}
    </>
  );
}
