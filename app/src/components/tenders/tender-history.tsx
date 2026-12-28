'use client';
// A project's tender history (contract 2.12): every tender for this stretch of road, the contracts NHAI's award lists
// give for it and curated awards, newest first. Five rows, then "Show all N"; grouped by year when the list is long.
// Each row: date · kind of work · stretch · value, then the outcome in plain words and its sources.
import {useState} from 'react';
import type {TenderRow} from '@/lib/model-extra';
import {tenderTitle} from './title';
import {OfficialLine} from './official-line';
import {useT} from '../i18n-client';
import {date, money} from '@/i18n';
import {External} from '../icons';
import {ListOutageNote} from './outage';

const SHOW = 5;
const GROUP_FROM = 8; // more rows than this: year headings

type T = ReturnType<typeof useT>;

const kmNum = (x: number) => String(Math.round(x * 1000) / 1000);
const rowDate = (r: TenderRow) => r.h?.date ?? r.published ?? r.h?.since ?? null;

function outcome(t: T, r: TenderRow): string {
  const o = r.h?.outcome;
  if (!o) return '';
  const d = o.date ? date(t, o.date) : null;
  const amount = o.amount_cr !== null && o.amount_cr !== undefined ? money(t, o.amount_cr * 1e7, true) : null;
  // a possible individual's name is never shown: the list names someone, and we say so without the name
  const name = o.withheld ? t('tenders.history.withheld') : o.contractor;
  switch (o.key) {
    case 'open':
      return d ? t('tenders.history.open', {date: d}) : '';
    // the closing date passed on the export's run date, whatever its source last said (contract 2.38, issue #65);
    // an award, a lowest bid or a re-tender has its own key and comes first
    case 'bids_closed':
      return d ? t('tenders.history.bids_closed', {date: d}) : t('tenders.bids_closed');
    // contract 2.45: read via FreeTender's open data, its closing date as we last read it: never "bids closed"
    case 'closing_passed':
      return t('tenders.history.closing_passed', {date: d ?? '', name: r.agg?.name ?? 'FreeTender', read: o.read ? date(t, o.read) : ''});
    case 'closed':
      return d ? t('tenders.history.closed', {date: d}) : t('tenders.history.closed_nodate');
    case 'awarded':
      if (name && d) return amount ? t('tenders.history.awarded', {name, date: d, amount}) : t('tenders.history.awarded_noamount', {name, date: d});
      if (name) return amount ? t('tenders.history.awarded_nodate', {name, amount}) : t('tenders.history.awarded_name', {name});
      return d ? t('tenders.history.awarded_plain', {date: d}) : t('glossary.LOA.term');
    case 'l1':
      return name ? (amount ? t('tenders.history.l1', {name, amount}) : t('tenders.history.l1_noamount', {name})) : t('tenders.history.to_award');
    case 'retendered':
      return d ? t('tenders.history.retendered', {date: d}) : t('card.retendered');
    case 'to_award':
      return d ? t('tenders.history.to_award_on', {date: d}) : t('tenders.history.to_award');
    case 'cancelled':
      return t('tenders.history.cancelled');
    default:
      return '';
  }
}

function Row({r, t}: {r: TenderRow; t: T}) {
  const h = r.h;
  const d = rowDate(r);
  const parts = [
    h?.work ? t('tenders.work.' + h.work) : null,
    h?.km ? t('tenders.history.km', {from: kmNum(h.km[0]), to: kmNum(h.km[1])}) : null,
    r.cost !== null && r.cost !== undefined ? (r.est ? t('tenders.history.est', {amount: money(t, r.cost * 1e7, true)}) : money(t, r.cost * 1e7, true)) : null,
  ].filter(Boolean);
  const srcs = h?.sources?.length ? h.sources : r.url ? [{label: null, url: r.url}] : [];
  return (
    <li className="th-row" data-outcome={h?.outcome?.key}>
      <p className="th-line">
        {d ? <time dateTime={d}>{date(t, d)}</time> : null}
        {parts.map((p, i) => (
          <span key={i}>
            {d || i ? t('list.dot') : ''}
            {p}
          </span>
        ))}
      </p>
      <p className="th-out">
        <span>{outcome(t, r)}</span>
        {srcs.map((s, i) => (
          <a key={i} className="src" href={s.url} target="_blank" rel="noopener noreferrer">
            {s.label ?? t('tenders.history.source')}
            <External />
            <span className="sr-only">{t('a11y.external')}</span>
          </a>
        ))}
      </p>
      {r.title ? <p className="th-title">{tenderTitle(t, r.title, r.tp)}</p> : null}
      {r.title ? <OfficialLine t={t} title={r.title} tp={r.tp} /> : null}
    </li>
  );
}

export function TenderHistory({rows}: {rows: TenderRow[]}) {
  const t = useT();
  const [all, setAll] = useState(false);
  // newest first (the data is oldest first)
  const list = [...rows].sort((a, b) => String(rowDate(b) ?? '').localeCompare(String(rowDate(a) ?? '')));
  const shown = all ? list : list.slice(0, SHOW);
  const groups: {year: string; rows: TenderRow[]}[] = [];
  for (const r of shown) {
    const y = (rowDate(r) ?? '').slice(0, 4) || '—';
    if (list.length > GROUP_FROM && groups.length && groups[groups.length - 1].year === y) groups[groups.length - 1].rows.push(r);
    else if (list.length > GROUP_FROM || !groups.length) groups.push({year: y, rows: [r]});
    else groups[0].rows.push(r);
  }
  return (
    <div className="th">
      <ListOutageNote rows={list} />
      <p className="tn-count">{t('tenders.history.count', {n: list.length})}</p>
      {groups.map((g) => (
        <div key={g.year + g.rows[0].id} className="th-group">
          {list.length > GROUP_FROM ? <h3 className="th-year">{g.year}</h3> : null}
          <ul className="th-list">
            {g.rows.map((r) => (
              <Row key={r.id} r={r} t={t} />
            ))}
          </ul>
        </div>
      ))}
      {list.length > SHOW ? (
        <button type="button" className="more-btn" aria-expanded={all} onClick={() => setAll((x) => !x)}>
          {all ? t('tenders.history.show_less') : t('tenders.history.show_all', {n: list.length})}
        </button>
      ) : null}
    </div>
  );
}
