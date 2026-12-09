'use client';
// /news/: the approved articles, newest first, with a sector filter kept in the URL (?sector=metro) and month headings.
import {useEffect, useMemo, useState} from 'react';
import Link from '@/components/link';
import {asset} from '@/lib/paths';
import type {NewsRow} from '@/lib/news-types';
import {SECTOR_WORD} from '@/lib/news-types';

const STEP = 20;
const month = (iso: string) => new Date(iso.slice(0, 7) + '-01').toLocaleDateString('en-IN', {month: 'long', year: 'numeric'});
const day = (iso: string) => new Date(iso).toLocaleDateString('en-IN', {day: 'numeric', month: 'long', year: 'numeric'});
const stateName = (s: string) => s.split('-').map((w) => (w === 'and' ? w : w[0].toUpperCase() + w.slice(1))).join(' ');

export function NewsList({rows}: {rows: NewsRow[]}) {
  const [sector, setSector] = useState('');
  const [shown, setShown] = useState(STEP);
  useEffect(() => {
    const s = new URLSearchParams(location.search).get('sector') ?? '';
    if (s && rows.some((r) => r.sector === s)) setSector(s);
  }, [rows]);
  const pick = (s: string) => {
    setSector(s);
    setShown(STEP);
    const q = new URLSearchParams(location.search);
    if (s) q.set('sector', s);
    else q.delete('sector');
    history.replaceState(history.state, '', location.pathname + (q.toString() ? '?' + q : ''));
  };
  const sectors = useMemo(() => [...new Set(rows.map((r) => r.sector))], [rows]);
  const list = rows.filter((r) => !sector || r.sector === sector);
  const groups: {m: string; rows: NewsRow[]}[] = [];
  for (const r of list.slice(0, shown)) {
    const m = r.published.slice(0, 7);
    if (groups[groups.length - 1]?.m !== m) groups.push({m, rows: []});
    groups[groups.length - 1].rows.push(r);
  }
  return (
    <div data-slot="news-list">
      {sectors.length > 1 ? (
        <div className="nw-bar hb-chips" role="group" aria-label="Filter by kind of project">
          <button type="button" className="hb-chip" aria-pressed={!sector} onClick={() => pick('')}>
            All <span className="count">{rows.length}</span>
          </button>
          {sectors.map((s) => (
            <button key={s} type="button" className="hb-chip" aria-pressed={sector === s} onClick={() => pick(s)}>
              {SECTOR_WORD[s] ?? s} <span className="count">{rows.filter((r) => r.sector === s).length}</span>
            </button>
          ))}
        </div>
      ) : null}
      {groups.map((g) => (
        <section key={g.m} className="nw-month" aria-label={month(g.m)}>
          <h2>{month(g.m)}</h2>
          <ul className="nw-list">
            {g.rows.map((r) => (
              <li key={r.slug} className="nw-row">
                <div>
                  <div className="nw-kick">
                    {SECTOR_WORD[r.sector] ?? r.sector} · {r.type_label}
                  </div>
                  <h3>
                    <Link prefetch={false} href={`/news/${r.slug}/`}>
                      {r.headline}
                    </Link>
                  </h3>
                  <p>{r.dek}</p>
                  <span className="nw-meta">
                    {day(r.published)}
                    {r.states.length ? ' · ' + r.states.map(stateName).join(', ') : ''}
                  </span>
                </div>
                {r.image ? <img className="nw-thumb" src={asset(r.image)} alt="" loading="lazy" width={168} height={90} /> : null}
              </li>
            ))}
          </ul>
        </section>
      ))}
      {list.length > shown ? (
        <button type="button" className="more-btn" onClick={() => setShown((x) => x + STEP)}>
          Show {Math.min(STEP, list.length - shown)} more
        </button>
      ) : null}
    </div>
  );
}
