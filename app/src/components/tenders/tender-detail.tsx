'use client';
// A tender's details (contract 2.22, data/tenders/d/<id>.json, served from R2): fetched the first time a row's
// "Details" opens, and by the share page /tenders/t/?id=<id>. Plain groups: key dates as a short timeline (past and
// coming, and the dates corrigenda moved), money, terms, where, the linked project, the documents, and how to open it on
// the portal (GePNIC / CPPP links work only inside a portal session: the Tender ID, a copy button and the clicks). The
// file holds nothing that changes with the day; what is past or next is worked out here against the reader's clock.
import './tender-detail.css';
import {useEffect, useId, useState} from 'react';
import Link from '@/components/link';
import {useT} from '../i18n-client';
import {date, money, num, daySpan} from '@/i18n';
import {asset} from '@/lib/paths';
import {showTitle} from '@/lib/names';
import {type TitlePlain, officialIfRewritten, tenderTitle} from './title';
import {projectLink} from './project-link';
import {loadTenderDir} from './tender-list';
import {Check, Chevron, External, Link as LinkIcon} from '../icons';
import {readOn, useTenderOutage} from './outage';
import {OutageLine} from './outage-note';
import {PORTAL_LABEL} from '@/lib/tender-portals';
import type {Aggregator} from '@/lib/model-extra';
import {rich} from '../rich';

type When = string; // "2026-12-30" or "2026-12-30T11:00" (IST, as the portal gives it)
export type TenderDetail = {
  v: number;
  id: string;
  tender_id: string | null;
  ref: string | null;
  portal: string | null;
  url: string | null;
  page: string | null;
  source: 'gepnic' | 'cppp' | 'metro' | 'site' | 'aggregator';
  /** contract 2.45: read from FreeTender's open data (source "aggregator"); absent otherwise */
  aggregator?: Omit<Aggregator, 'read'>;
  title: string;
  /** contract 2.34: the readable title per language (tender_titles.py); absent when the official title is shown */
  title_plain?: TitlePlain | null;
  work: string | null;
  org: string | null;
  org_chain: string[];
  sector: string | null;
  kind: string | null;
  dates: Partial<Record<'published' | 'docs_from' | 'docs_to' | 'prebid' | 'clar_from' | 'clar_to' | 'bids_from' | 'bids_to' | 'open', When>>;
  places: {prebid_place?: string; open_place?: string};
  closing_original: When | null;
  moves: ({no: number; on: When | null} & Partial<Record<string, [When, When]>>)[];
  corrigenda: {no: number | null; title: string | null; type: string | null}[];
  money: {value?: number; value_basis?: string; emd?: number; emd_pct?: string; emd_exempt?: boolean; fee?: number; fee_exempt?: boolean; processing_fee?: number};
  terms: {tender_type?: string; contract?: string; form?: string; category?: string; product?: string; sub_category?: string; period_days?: number; validity_days?: number; covers?: number; tenderer_class?: string};
  where: {location?: string; district?: string; state?: string; office?: string; office_pin?: string};
  docs: {name: string; desc?: string | null; kb?: number | null; url?: string}[];
  docs_more: number;
  docs_public: boolean;
  project: {id: string; name?: string} | null;
};

const cache = new Map<string, Promise<TenderDetail | null>>();
/** null when the tender has no detail file (404) */
export function loadTenderDetail(id: string): Promise<TenderDetail | null> {
  if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id)) return Promise.resolve(null);
  if (!cache.has(id))
    cache.set(
      id,
      fetch(asset(`data/tenders/d/${id}.json`))
        .then((r) => {
          if (r.status === 404) return null;
          if (!r.ok) throw new Error(String(r.status));
          return r.json() as Promise<TenderDetail>;
        })
        .catch((e) => {
          cache.delete(id);
          throw e;
        }),
    );
  return cache.get(id)!;
}

type Tt = ReturnType<typeof useT>;
const day = (w: When | null | undefined) => (w ? w.slice(0, 10) : null);
/** "30-Dec-2026, 11:00" (the time only when the portal gives one) */
const when = (t: Tt, w: When | null | undefined) => (w ? date(t, w.slice(0, 10)) + (w.length > 10 && w.slice(11, 16) !== '00:00' ? t('tenders.detail.at_time', {time: w.slice(11, 16)}) : '') : null);
/** now in IST as "YYYY-MM-DDTHH:MM", to compare with the portal's own times */
const nowIst = () => new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 16);

// portals, the metro corporations' and the state departments' own tender pages (config/*tender_pages.toml keys)
const portalName = (t: Tt, id: string | null) => (id ? PORTAL_LABEL[id] ?? t('tenders.portal_generic', {portal: id.toUpperCase()}) : t('tenders.portal_word'));

/** The copy button: the Tender ID to the clipboard, "Copied" for a moment (announced). */
function CopyId({text, t}: {text: string; t: Tt}) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    setDone(true);
    setTimeout(() => setDone(false), 2200);
  };
  return (
    <button type="button" className="btn td-copy" onClick={copy} data-slot="tender-copy">
      {done ? <Check /> : null}
      <span aria-live="polite">{done ? t('tenders.detail.copied') : t('tenders.detail.copy')}</span>
    </button>
  );
}

type Step = {k: string; label: string; from?: When; to?: When; place?: string; moved: number; first?: When | null};
/** Key dates in order: each past, the next one, or later; a date a corrigendum moved says how often and from when. */
function Timeline({d, t}: {d: TenderDetail; t: Tt}) {
  const [now, setNow] = useState<string | null>(null);
  useEffect(() => setNow(nowIst()), []);
  const D = d.dates;
  const movedOf = (k: string) => d.moves.filter((m) => m[k]);
  const firstOf = (k: string) => (movedOf(k)[0]?.[k] as [When, When] | undefined)?.[0] ?? null;
  const steps: Step[] = [
    {k: 'published', label: t('tenders.detail.d.published'), to: D.published, moved: 0},
    {k: 'docs', label: t('tenders.detail.d.docs'), from: D.docs_from, to: D.docs_to, moved: movedOf('docs_to').length, first: firstOf('docs_to')},
    {k: 'prebid', label: t('tenders.detail.d.prebid'), to: D.prebid, place: d.places.prebid_place, moved: movedOf('prebid').length, first: firstOf('prebid')},
    {k: 'clar', label: t('tenders.detail.d.clar'), from: D.clar_from, to: D.clar_to, moved: movedOf('clar_to').length, first: firstOf('clar_to')},
    {k: 'bids', label: t('tenders.detail.d.bids'), from: D.bids_from, to: D.bids_to, moved: movedOf('bids_to').length, first: firstOf('bids_to') ?? (d.closing_original && day(d.closing_original) !== day(D.bids_to) ? d.closing_original : null)},
    {k: 'open', label: t('tenders.detail.d.open'), to: D.open, place: d.places.open_place, moved: movedOf('open').length, first: firstOf('open')},
  ].filter((s) => s.to || s.from);
  const end = (s: Step) => s.to ?? s.from ?? '';
  const nextIx = now ? steps.findIndex((s) => end(s) >= now) : -1;
  return (
    <ol className="td-time" data-slot="tender-timeline">
      {steps.map((s, i) => {
        const state = !now ? '' : end(s) < now ? 'past' : i === nextIx ? 'next' : 'later';
        return (
          <li key={s.k} className={'td-step' + (state ? ' is-' + state : '')} data-step={s.k} data-state={state || undefined}>
            <span className="td-dot" aria-hidden="true" />
            <span className="td-what">
              {s.label}
              {state ? <span className="sr-only"> ({t('tenders.detail.state.' + state)})</span> : null}
            </span>
            <span className="td-when">
              {s.from && s.to && day(s.from) !== day(s.to) ? t('tenders.detail.range', {from: when(t, s.from)!, to: when(t, s.to)!}) : when(t, s.to ?? s.from)}
              {s.place ? <span className="td-place">{t('list.dot') + s.place}</span> : null}
            </span>
            {s.moved > 0 || s.first ? (
              <span className="td-moved">{s.moved > 0 ? t('tenders.detail.moved', {n: s.moved, date: when(t, s.first) ?? ''}) : t('tenders.detail.moved_first', {date: when(t, s.first) ?? ''})}</span>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}

const WHAT = ['bids_to', 'open', 'docs_to', 'prebid', 'clar_to', 'clar_from', 'docs_from', 'bids_from'] as const;
function Moves({d, t}: {d: TenderDetail; t: Tt}) {
  if (!d.moves.length) return null;
  return (
    <details className="td-fold" data-slot="tender-moves">
      <summary>
        {t('tenders.detail.moves_title', {n: d.moves.length})}
        <Chevron />
      </summary>
      <ul className="td-list">
        {d.moves.map((m, i) => (
          <li key={i}>
            <b>{t('tenders.detail.corr_no', {n: m.no})}</b>
            {m.on ? t('list.dot') + t('tenders.detail.published_on', {date: when(t, m.on)!}) : ''}
            {': '}
            {WHAT.filter((k) => m[k])
              .map((k) => t('tenders.detail.move', {what: t('tenders.detail.w.' + k), from: when(t, (m[k] as [When, When])[0])!, to: when(t, (m[k] as [When, When])[1])!}))
              .join(t('list.semi'))}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** label / value rows of one group; empty values are left out, an empty group is not drawn */
function Group({title, rows, slot}: {title: string; rows: [string, React.ReactNode][]; slot: string}) {
  const r = rows.filter(([, v]) => v !== null && v !== undefined && v !== '');
  if (!r.length) return null;
  return (
    <section className="td-group" data-slot={slot}>
      <h4>{title}</h4>
      <dl className="td-dl">
        {r.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

const yesNo = (t: Tt, v: boolean | undefined, yes: string, no: string) => (v === undefined ? null : t(v ? yes : no));

/** The groups of one tender. `estimate`: the row's value when the portal published none (estimated from the EMD). */
export function TenderDetailView({d, t, estimate, share = true}: {d: TenderDetail; t: Tt; estimate?: {cr: number; est: boolean} | null; share?: boolean}) {
  const [np, setNp] = useState<Set<string> | null>(null);
  useEffect(() => {
    if (!d.project) return;
    loadTenderDir()
      .then((x) => setNp(new Set(x.np ?? [])))
      .catch(() => setNp(new Set()));
  }, [d.project]);
  const M = d.money;
  const T = d.terms;
  const W = d.where;
  const value = M.value
    ? money(t, M.value, true)
    : estimate
      ? estimate.est
        ? t('tenders.detail.value_est', {amount: money(t, estimate.cr * 1e7, true)})
        : money(t, estimate.cr * 1e7, true)
      : null;
  const emd = M.emd ? [money(t, M.emd, true), M.emd_pct ? t('tenders.detail.emd_pct', {pct: M.emd_pct}) : null, yesNo(t, M.emd_exempt, 'tenders.detail.exempt_yes', 'tenders.detail.exempt_no')].filter(Boolean).join(t('list.dot')) : null;
  const fee = M.fee ? [money(t, M.fee, true), yesNo(t, M.fee_exempt, 'tenders.detail.exempt_yes', 'tenders.detail.exempt_no')].filter(Boolean).join(t('list.dot')) : null;
  const pin = W.office_pin ? t('tenders.detail.pin', {pin: W.office_pin}) : null;
  const projHref = d.project && np && !np.has(d.project.id) ? projectLink(d.project.id) : null;
  // the publisher's own page (a metro corporation's, a state department's list): its reference, three steps
  const own = d.source === 'metro' || d.source === 'site';
  // contract 2.45: read from FreeTender's open data: open it there; it links the portal's notice
  const agg = d.source === 'aggregator' && d.aggregator ? d.aggregator : null;
  const how = agg ? 'aggregator' : own ? d.source : 'portal';
  const steps = own || agg ? ['1', '2', '3'] : ['1', '2', '3', '4'];
  const portal = portalName(t, d.portal);
  const shareHref = `/tenders/t/?id=${d.id}`;
  // its portal is down (contract 2.29): when we last read it
  const read = readOn(useTenderOutage(), d.portal);
  // the title as the portal published it, when the page shows a readable one (contract 2.34)
  const official = officialIfRewritten(t, d.title, d.title_plain);
  const sourceHref = d.page ?? d.url;
  return (
    <div className="td" data-slot="tender-detail">
      {read ? <OutageLine text={t('tenders.outage.detail', {date: date(t, read)})} /> : null}
      {official ? (
        <p className="official td-official" data-slot="tender-official">
          <span>{t('tenders.detail.official_title')}</span> {official}
          {sourceHref ? (
            <>
              {t('list.dot')}
              <a className="src" href={sourceHref} target="_blank" rel="noopener noreferrer">
                {t('tenders.open_on', {portal})}
                <External />
                <span className="sr-only">{t('a11y.external')}</span>
              </a>
            </>
          ) : null}
        </p>
      ) : null}
      {d.work ? <p className="td-work">{showTitle(d.work, t('tenders.name_withheld'))}</p> : null}
      {agg ? (
        <section className="td-group td-agg" data-slot="tender-aggregator-detail">
          <h4>{t('tenders.agg.title')}</h4>
          <p>
            {rich(
              t,
              'tenders.agg.detail',
              {
                name: (
                  <a href={agg.page ?? agg.site} target="_blank" rel="noopener noreferrer">
                    {agg.name}
                  </a>
                ),
                licence: (
                  <a href={agg.licence_url} target="_blank" rel="noopener noreferrer license">
                    {agg.licence}
                  </a>
                ),
              },
              {host: agg.site.replace(/^https?:\/\//, '').replace(/\/$/, ''), portal: agg.origin ?? t('tenders.portal_word')},
            )}
          </p>
        </section>
      ) : null}
      <section className="td-group" data-slot="tender-dates">
        <h4>{t('tenders.detail.dates_title')}</h4>
        <Timeline d={d} t={t} />
        <Moves d={d} t={t} />
      </section>
      <Group
        title={t('tenders.detail.money_title')}
        slot="tender-money"
        rows={[
          [M.value ? t('tenders.detail.value') : t('tenders.detail.value_row'), value],
          [t('tenders.detail.emd'), emd],
          [t('tenders.detail.fee'), fee],
          [t('tenders.detail.processing'), M.processing_fee ? money(t, M.processing_fee, true) : null],
        ]}
      />
      <Group
        title={t('tenders.detail.terms_title')}
        slot="tender-terms"
        rows={[
          [t('tenders.detail.tender_type'), T.tender_type],
          [t('tenders.detail.contract'), [T.contract, T.form].filter(Boolean).join(t('list.dot'))],
          [t('tenders.detail.period'), T.period_days ? daySpan(t, T.period_days) : null],
          [t('tenders.detail.validity'), T.validity_days ? t('tenders.detail.days', {n: T.validity_days}) : null],
          [t('tenders.detail.covers'), T.covers ? num(T.covers) : null],
          [t('tenders.detail.category'), [T.category, T.product, T.sub_category].filter(Boolean).join(t('list.dot'))],
          [t('tenders.detail.tenderer_class'), T.tenderer_class],
        ]}
      />
      <Group
        title={t('tenders.detail.where_title')}
        slot="tender-where"
        rows={[
          [t('tenders.detail.location'), W.location],
          [t('tenders.detail.district'), [W.district, W.state].filter(Boolean).join(', ')],
          [t('tenders.detail.office'), W.office ? [W.office, pin].filter(Boolean).join(t('list.dot')) : null],
          [t('tenders.detail.org'), d.org_chain.length ? d.org_chain.join(' › ') : d.org],
        ]}
      />
      {d.project ? (
        <section className="td-group" data-slot="tender-project">
          <h4>{t('tenders.detail.project_title')}</h4>
          <p>
            {projHref ? (
              <Link prefetch={false} href={projHref}>
                {d.project.name ?? t('tenders.linked_open')}
              </Link>
            ) : (
              d.project.name ?? null
            )}
          </p>
        </section>
      ) : null}
      {d.docs.length ? (
        <section className="td-group" data-slot="tender-docs">
          <h4>{t('tenders.detail.docs_title')}</h4>
          <ul className="td-list td-docs">
            {d.docs.map((x, i) => (
              <li key={i}>
                {x.url ? (
                  <a href={x.url} target="_blank" rel="noopener noreferrer" data-slot="tender-doc-link">
                    {x.name}
                    <External />
                    <span className="sr-only">{t('a11y.external')}</span>
                  </a>
                ) : (
                  <span className="td-docname">{x.name}</span>
                )}
                {x.desc && x.desc !== x.name ? <span className="td-muted">{t('list.dot') + x.desc}</span> : null}
                {x.kb ? <span className="td-muted">{t('list.dot') + t('tenders.detail.kb', {n: num(x.kb, x.kb < 10 ? 1 : 0)})}</span> : null}
              </li>
            ))}
          </ul>
          {d.docs_more ? <p className="td-muted">{t('tenders.detail.docs_more', {n: num(d.docs_more)})}</p> : null}
          <p className="td-note">{d.docs_public ? t('tenders.detail.docs_public', {portal}) : t('tenders.detail.docs_portal')}</p>
        </section>
      ) : null}
      {d.corrigenda.length ? (
        <section className="td-group" data-slot="tender-corrigenda">
          <h4>{t('tenders.detail.corr_title', {n: d.corrigenda.length})}</h4>
          <ul className="td-list">
            {d.corrigenda.map((c, i) => (
              <li key={i}>
                {[c.title, c.type ? t('tenders.detail.corr_type', {type: c.type}) : null].filter(Boolean).join(' ')}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <section className="td-group td-portal" data-slot="tender-portal">
        <h4>{t('tenders.detail.portal_title')}</h4>
        {d.tender_id || d.ref ? (
          <p className="td-id">
            <span>
              {own ? t('tenders.detail.ref') : t('tenders.detail.tender_id')} <code data-slot="tender-id">{own ? d.ref ?? d.tender_id : d.tender_id}</code>
            </span>
            <CopyId text={(own ? d.ref ?? d.tender_id : d.tender_id) ?? ''} t={t} />
            {share ? (
              <a className="btn td-share" href={shareHref} data-slot="tender-share">
                <LinkIcon />
                {t('tenders.detail.share')}
              </a>
            ) : null}
          </p>
        ) : null}
        <ol className="td-steps">
          {steps.map((k) => (
            <li key={k}>
              {k === '1' ? (
                <>
                  {t(`tenders.detail.steps.${how}.1`, {portal})}{' '}
                  {d.page ?? d.url ? (
                    <a href={(d.page ?? d.url)!} target="_blank" rel="noopener noreferrer">
                      {portal}
                      <External />
                      <span className="sr-only">{t('a11y.external')}</span>
                    </a>
                  ) : null}
                </>
              ) : (
                t(`tenders.detail.steps.${how}.${k}`, {id: d.tender_id ?? '', ref: d.ref ?? d.tender_id ?? '', org: d.org_chain[0] ?? d.org ?? ''})
              )}
            </li>
          ))}
        </ol>
        {/* a state department's list: its bids are not on a captcha-gated portal page we could point to */}
        {d.source !== 'site' ? (
          <p className="td-note" data-slot="tender-captcha">
            {t('tenders.detail.captcha')}
          </p>
        ) : null}
      </section>
    </div>
  );
}

/** A row's "Details" toggle and its panel (lazy: the file is fetched the first time it opens). */
export function TenderDetailToggle({id, estimate}: {id: string; estimate?: {cr: number; est: boolean} | null}) {
  const t = useT();
  const pid = useId();
  const [open, setOpen] = useState(false);
  const [d, setD] = useState<TenderDetail | null | undefined>(undefined);
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle');
  const toggle = () => {
    const next = !open;
    setOpen(next);
    if (next && d === undefined && state !== 'loading') {
      setState('loading');
      loadTenderDetail(id)
        .then((x) => (setD(x), setState('idle')))
        .catch(() => setState('error'));
    }
  };
  return (
    <>
      <button type="button" className="td-toggle" aria-expanded={open} aria-controls={pid} onClick={toggle} data-slot="tender-details-toggle">
        {t('tenders.detail.toggle')}
        <Chevron />
      </button>
      <div id={pid} className="td-panel" hidden={!open} data-slot="tender-details-panel">
        {open ? (
          state === 'loading' ? (
            <p role="status">{t('tenders.detail.loading')}</p>
          ) : state === 'error' ? (
            <p role="alert">{t('tenders.detail.failed')}</p>
          ) : d === null ? (
            <p>{t('tenders.detail.none')}</p>
          ) : d ? (
            <TenderDetailView d={d} t={t} estimate={estimate} />
          ) : null
        ) : null}
      </div>
    </>
  );
}

/** The share page's body (/tenders/t/?id=<id>): the id from the address, then the same groups as the row's panel. */
export function TenderShare({asOf}: {asOf: string}) {
  const t = useT();
  const [id, setId] = useState<string | null>(null);
  const [d, setD] = useState<TenderDetail | null | undefined>(undefined);
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle');
  useEffect(() => {
    const x = new URLSearchParams(location.search).get('id')?.trim().toLowerCase() ?? '';
    setId(x);
    if (!x) return;
    setState('loading');
    loadTenderDetail(x)
      .then((v) => (setD(v), setState('idle')))
      .catch(() => setState('error'));
  }, []);
  useEffect(() => {
    if (d?.title) document.title = `${tenderTitle(t, d.title, d.title_plain).slice(0, 80)} · ${t('tenders.detail.share_title')}`;
  }, [d, t]);
  if (id === null) return <p role="status">{t('tenders.detail.loading')}</p>;
  if (!id) return <p data-slot="tender-share-none">{t('tenders.detail.share_none')}</p>;
  if (state === 'loading') return <p role="status">{t('tenders.detail.loading')}</p>;
  if (state === 'error') return <p role="alert">{t('tenders.detail.failed')}</p>;
  if (d === null) return <p data-slot="tender-share-none">{t('tenders.detail.share_missing', {date: date(t, asOf)})}</p>;
  if (!d) return null;
  const lead = [d.org, d.where.district ? t('tenders.where', {district: d.where.district, state: d.where.state ?? ''}) : d.where.state, d.sector ? t('tenders.sector.' + d.sector) : null].filter(Boolean).join(t('list.dot'));
  return (
    <article className="td-page" data-slot="tender-share-page">
      <p className="tn-lead">{lead}</p>
      <h2 className="td-title" data-slot="tender-share-title">
        {tenderTitle(t, d.title, d.title_plain)}
      </h2>
      <TenderDetailView d={d} t={t} share={false} />
    </article>
  );
}
