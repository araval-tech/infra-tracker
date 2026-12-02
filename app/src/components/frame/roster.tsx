// The contract packages published sources list for a road (contract 2.23, config/package_rosters.toml): the ones with
// no record here first, with their sourced facts and no status; the rest fold to links. Only shown, never counted.
// No hooks: the corridor page and the expressway's project page (rendered in the browser too) both use it.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {date, dots, money, num} from '@/i18n';
import type {Roster, RosterMissing, RosterPackage} from '@/lib/model-extra';
import {projectHref} from '@/lib/paths';
import {SrcLinks} from '../evidence';
import {Section} from './frame';

const dec = (x: number) => num(x, x % 1 ? ((x * 10) % 1 ? 2 : 1) : 0);

/** where it lies: end places, km from–to (each stretch), length */
const where = (t: T, e: RosterPackage) =>
  dots(t, [e.place, ...e.km.map(([a, b]) => t('corridor.km', {from: dec(a), to: dec(b)})), e.len ? t('frame.list.km', {km: dec(e.len)}) : null]);

/** what is known of its status, and the reason when a record here could not be matched for certain */
const state = (t: T, e: RosterMissing): [string, string] => {
  const on = e.listed && e.listed_on ? t('roster.listed.' + e.listed, {date: date(t, e.listed_on)}) : null;
  const why = e.why && t.has('roster.why.' + e.why) ? t('roster.why.' + e.why) : null;
  return e.state === 'listed' && on ? [on, why ?? ''] : [t('roster.none'), dots(t, [on, why])];
};

const given = (t: T, e: RosterMissing) =>
  dots(t, [
    e.builder ? t('roster.builder', {name: e.builder}) : null,
    e.awarded ? t('roster.awarded', {date: date(t, e.awarded)}) : null,
    e.cost_cr ? t('roster.cost', {amount: money(t, e.cost_cr * 1e7, true)}) : null,
  ]);

export function RosterSection({r, t}: {r: Roster | null | undefined; t: T}) {
  if (!r) return null;
  const note = (e: RosterPackage) => (e.news ? t('roster.news') : null);
  return (
    <Section id="s-roster" title={t('roster.title')} className="f-roster">
      <p className="w2-lede" data-slot="roster-count">
        {dots(t, [t('roster.count', {n: r.listed}), t('roster.with', {n: r.found.length}), r.missing.length ? t('roster.without', {n: r.missing.length}) : null])}
      </p>
      {r.totals.length || r.no_total ? (
        <div data-slot="roster-totals">
          <h3 className="hub-h3">{t('roster.totals')}</h3>
          <ul className="f-notes">
            {r.totals.map((x, i) => (
              <li key={i}>
                <b>{x.whole ? t('roster.total', {n: x.n}) : t('roster.total_part', {n: x.n})}</b> <q lang="en">{x.quote}</q> <SrcLinks sources={[x.src]} t={t} max={1} label />
                {x.src.date ? <span className="b-meta"> {date(t, x.src.date)}</span> : null}
              </li>
            ))}
            {r.differ ? <li>{t('roster.differ')}</li> : null}
            {r.no_total ? <li>{t('roster.no_total')}</li> : null}
          </ul>
        </div>
      ) : null}
      {r.missing.length ? (
        <>
          <h3 className="hub-h3">{t('roster.without_head', {n: r.missing.length})}</h3>
          <ul className="b-list" data-slot="roster-missing">
            {r.missing.map((e, i) => (
              <li key={i} className="b-row" data-state={e.state}>
                <span className="b-name">
                  {e.label} <SrcLinks sources={e.src} t={t} />
                </span>
                {where(t, e) ? <span className="b-meta">{where(t, e)}</span> : null}
                {given(t, e) ? <span className="b-meta">{given(t, e)}</span> : null}
                <span className="b-meta f-roster-state">
                  <b>{state(t, e)[0]}</b>
                  {state(t, e)[1] ? t('list.dot') + state(t, e)[1] : null}
                  {e.tender ? (
                    <>
                      {t('list.dot')}
                      <Link prefetch={false} href={`/tenders/t/?id=${e.tender}`}>
                        {t('roster.tender')}
                      </Link>
                    </>
                  ) : null}
                </span>
                {note(e) ? <span className="b-meta">{note(e)}</span> : null}
              </li>
            ))}
          </ul>
          <p className="b-meta">{t('roster.not_counted')}</p>
        </>
      ) : null}
      {r.found.length ? (
        <details className="fold-line">
          <summary>{t('roster.with_fold', {n: r.found.length})}</summary>
          <ul className="b-list" data-slot="roster-found">
            {r.found.map((e, i) => (
              <li key={i} className="b-row">
                <span className="b-name">
                  {e.page ? (
                    <Link prefetch={false} href={projectHref(e.id)}>
                      {e.label}
                    </Link>
                  ) : (
                    e.label
                  )}{' '}
                  <SrcLinks sources={e.src} t={t} max={2} />
                </span>
                {dots(t, [where(t, e), note(e)]) ? <span className="b-meta">{dots(t, [where(t, e), note(e)])}</span> : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </Section>
  );
}
