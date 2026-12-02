// The contract packages of a metro line (contract 2.13, metro.packages; `also` and the source tiers from 2.28): one row
// per package with its kind, contractor, work, status, award date, value and who states it. The latest `shown` are
// visible, the rest fold, as the awards below do (awards.tsx). Only listed: no status or count of the line reads it, a
// tender stays a tender, and a date or value no source prints is said to be missing. Server-rendered, no hooks.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {date, dots, money} from '@/i18n';
import {SrcLinks, mSrc} from '@/components/evidence';
import type {MetroPackage} from '@/lib/model-extra';
import {showTitle} from '@/lib/names';
import {shortWhat, WHAT_MAX} from './awards';

const firm = (t: T, x: {contractor: string | null; withheld: boolean}) => x.contractor ?? (x.withheld ? t('tenders.name_withheld') : null);
// two withheld names are never called the same: what each one is, is not known
const same = (a: string | null, b: string | null) => !!a && !!b && a.toLowerCase().replace(/[^a-z0-9]/g, '') === b.toLowerCase().replace(/[^a-z0-9]/g, '');
const gst = (t: T, x: {incl_gst: boolean | null}) => (x.incl_gst === true ? ' ' + t('metro.award_gst_incl') : x.incl_gst === false ? ' ' + t('metro.award_gst_excl') : '');

/** the value in words: a figure (an estimate says so), the source's own words, or that none is published */
function value(t: T, p: MetroPackage): string {
  if (p.value_inr) return (p.value_kind === 'estimate' ? t('metro.packages.estimate', {amount: money(t, p.value_inr, true)}) : money(t, p.value_inr, true)) + gst(t, p);
  return p.value_text ? t('metro.packages.value_stated', {text: p.value_text}) : t('metro.packages.no_value');
}

/** what another source adds: its contractor when it is another spelling, its value when it differs, or that it names the
 *  same contractor (never for a withheld name); null when it adds nothing */
function alsoText(t: T, a: MetroPackage['also'][number], p: MetroPackage): string | null {
  const sameFirm = same(a.contractor, p.contractor);
  const parts = [sameFirm ? null : firm(t, a), a.value_inr && a.value_inr !== p.value_inr ? money(t, a.value_inr, true) : null].filter(Boolean);
  return parts.length ? parts.join(t('list.comma')) : sameFirm ? t('metro.packages.same') : null;
}

function Row({p, t}: {p: MetroPackage; t: T}) {
  const tender = p.status !== 'awarded';
  const who = tender ? null : firm(t, p);
  const title = showTitle(p.title, t('tenders.name_withheld'));
  const meta = dots(t, [p.kind ? t.msg(p.kind) : null, p.status_label ? t.msg(p.status_label) : null, tender && p.closing ? t('tenders.due', {date: date(t, p.closing)}) : null, tender || p.date ? null : t('metro.packages.no_date'), value(t, p), t('metro.packages.tier.' + p.tier)]);
  const also = p.also.filter((a) => alsoText(t, a, p));
  return (
    <li data-tier={p.tier} data-status={p.status}>
      <time dateTime={p.date ?? undefined} title={p.date_kind ?? undefined}>
        {p.date ? date(t, p.date) : '—'}
      </time>
      <div>
        <p>
          {who ? (
            <>
              <span className="aw-who">{who}</span>
              {t('list.dot')}
            </>
          ) : null}
          <span title={title.length > WHAT_MAX ? title : undefined}>{shortWhat(title)}</span>{' '}
          {tender && p.tender ? (
            <Link prefetch={false} href={`/tenders/t/?id=${p.tender}`}>
              {t('roster.tender')}
            </Link>
          ) : (
            <SrcLinks sources={mSrc(t, p.src)} t={t} />
          )}
        </p>
        <p className="b-meta">{meta}</p>
        {also.map((a, i) => (
          <p key={i} className="b-meta">
            {t('metro.packages.also', {
              tier: t('metro.packages.tier.' + a.tier),
              text: alsoText(t, a, p),
            })}{' '}
            <SrcLinks sources={mSrc(t, a.src)} t={t} />
          </p>
        ))}
      </div>
    </li>
  );
}

export function PackageList({rows, t, shown = 5}: {rows: MetroPackage[]; t: T; shown?: number}) {
  if (!rows.length) return null;
  const head = rows.slice(0, shown);
  const rest = rows.slice(shown);
  return (
    <>
      <p className="f-small">{t('metro.packages.note')}</p>
      <ul className="story-list aw-list pk-list" data-slot="metro-packages">
        {head.map((p) => (
          <Row key={p.id} p={p} t={t} />
        ))}
      </ul>
      {rest.length ? (
        <details className="aw-more">
          <summary>{t('metro.packages.all', {n: rows.length})}</summary>
          <ul className="story-list aw-list pk-list">
            {rest.map((p) => (
              <Row key={p.id} p={p} t={t} />
            ))}
          </ul>
        </details>
      ) : null}
    </>
  );
}
