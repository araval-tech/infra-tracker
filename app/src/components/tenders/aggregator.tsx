// Contract 2.45: a tender read from an aggregator's open data (FreeTender, freetender.net, CC BY 4.0), not from its
// portal: the portal shows us a captcha since 24-Nov-2026. Every row, detail panel and count built from such rows says
// so: who gave it (linked, with its licence, as the licence asks), the portal it read the notice from, and that we
// could not check it there. Shared (server and client components): no hooks.
import type {Aggregator} from '@/lib/model-extra';
import type {T} from '@/i18n';
import {date, num} from '@/i18n';
import {rich} from '../rich';

const host = (a: Aggregator) => a.site.replace(/^https?:\/\//, '').replace(/\/$/, '');

/** "Via FreeTender (freetender.net, CC BY 4.0), read from Uttar Pradesh eTender; not checked against the portal, which
 *  shows us a captcha": the name links the tender's notice page there (its site when there is none), the licence
 *  its text. */
export function AggLine({a, t}: {a: Aggregator; t: T}) {
  const name = (
    <a href={a.page ?? a.site} target="_blank" rel="noopener noreferrer" data-slot="tender-aggregator-link">
      {a.name}
    </a>
  );
  const licence = (
    <a href={a.licence_url} target="_blank" rel="noopener noreferrer license">
      {a.licence}
    </a>
  );
  return (
    <p className="tn-meta tn-agg" data-slot="tender-aggregator">
      {rich(t, 'tenders.agg.line', {name, licence}, {host: host(a), portal: a.origin ?? t('tenders.portal_word')})}
    </p>
  );
}

/** A row's closing date once it has passed: "bids closed" only when the aggregator follows the portals' corrigenda,
 *  else "closing date passed, per FreeTender as last read on <day>". null: say what the page says for any tender. */
export function aggClosed(t: T, a: Aggregator | null | undefined, due: string): string | null {
  if (!a || a.corrigenda) return null;
  return t('tenders.agg.closed', {date: date(t, due), name: a.name, read: a.read ? date(t, a.read) : t('tenders.portal_word')});
}

/** "Of these, N come via FreeTender (…)": under a count of tenders some of which came from the aggregator. */
export function AggCount({n, a, t}: {n: number; a: Pick<Aggregator, 'name' | 'site' | 'licence' | 'licence_url'>; t: T}) {
  if (!n) return null;
  const name = (
    <a href={a.site} target="_blank" rel="noopener noreferrer">
      {a.name}
    </a>
  );
  const licence = (
    <a href={a.licence_url} target="_blank" rel="noopener noreferrer license">
      {a.licence}
    </a>
  );
  return (
    <p className="tn-agg-count" data-slot="tender-aggregator-count">
      {rich(t, 'tenders.agg.count', {name, licence}, {n: num(n), host: host(a as Aggregator)})}
    </p>
  );
}

/** The aggregator of a list of rows (the first row that has one), for its count line. */
export const aggOf = (rows: {agg?: Aggregator | null}[]): Aggregator | null => rows.find((r) => r.agg)?.agg ?? null;
