// Charts for the agency and builder pages (styles: ./viz.css). Server components: static inline SVG and HTML made at
// build time, so every chart shows without JavaScript and adds no file. The method (docs: the dataviz skill):
//   * one series = one colour (the site's slate --metro-neutral); status colours only where the colour means a
//     status (the map's: --late, --ontime, --open, --done, --notstarted, --notstarted-2), in one fixed order that
//     passes the colour-blind adjacency check in both themes (scripts: validate_palette.js, 30-Nov-2026);
//   * bars at most 24 px thick, 4 px rounded at the data end, square at the baseline; 2 px surface gaps; hairline
//     grid; values at the bar tip; text in text colours, never in the series colour;
//   * every chart carries a text alternative: its rows are text (bars), or a visually hidden table (columns);
//     a native tooltip (<title>) on each mark repeats its value.
import './viz.css';
import Link from '@/components/link';
import type {T} from '@/i18n';
import {num} from '@/i18n';
import type {Bucket} from '@/lib/firms-data';

/** The status segments, in the order that keeps neighbours apart for colour-blind readers (validated). */
export const SEGMENTS = ['late', 'building', 'open', 'not_started', 'done', 'cancelled', 'planned', 'unknown', 'awarded', 'other_work'] as const;
export type Segment = (typeof SEGMENTS)[number];
// the colours: viz.css, [data-seg] (the map's status tokens: icons.tsx)
export const segLabel = (t: T, s: Segment) => (s === 'late' ? t('firms.v.s_late') : s === 'building' ? t('firms.v.s_building') : t('firms.s.' + s));

/** Status counts split for the bar: being built past its due date apart from the rest being built. */
export function segments(by: Partial<Record<Bucket, number>>, late = 0): {s: Segment; n: number}[] {
  const b = by.building ?? 0;
  const map: Record<Segment, number> = {late: Math.min(late, b), building: b - Math.min(late, b), open: by.open ?? 0, not_started: by.not_started ?? 0, done: by.done ?? 0, cancelled: by.cancelled ?? 0, planned: by.planned ?? 0, unknown: by.unknown ?? 0, awarded: by.awarded ?? 0, other_work: by.other_work ?? 0};
  return SEGMENTS.map((s) => ({s, n: map[s]})).filter((x) => x.n > 0);
}
const pct = (n: number, total: number) => (total ? Math.round((n / total) * 100) : 0);

/** A part-to-whole bar of statuses. `thin`: 8 px, no legend (a table row: the row's own figures beside it);
 *  otherwise 16 px with a legend that names each part with its count and share. */
export function StatusBar({t, segs, thin, label}: {t: T; segs: {s: Segment; n: number}[]; thin?: boolean; label?: string}) {
  const total = segs.reduce((a, x) => a + x.n, 0);
  if (!total) return null;
  const parts = segs.map((x) => `${segLabel(t, x.s)} ${num(x.n)}`).join(t('list.dot'));
  const name = label ?? t('firms.v.bar_label', {n: num(total), parts});
  return (
    <div className={'fv-status' + (thin ? ' is-thin' : '')} data-slot="status-bar">
      {/* a table row's thin bar names every part in one tooltip (its row has the figures); the tall bar per part */}
      <div className="fv-seg" role="img" aria-label={name} title={thin ? name : undefined}>
        {segs.map((x) => (
          <span key={x.s} className="fv-part" data-seg={x.s} style={{flexGrow: x.n}} title={thin ? undefined : `${segLabel(t, x.s)}: ${num(x.n)} (${pct(x.n, total)}%)`} />
        ))}
      </div>
      {thin ? null : (
        <ul className="fv-legend">
          {segs.map((x) => (
            <li key={x.s}>
              <span className="fv-key" data-seg={x.s} aria-hidden="true" />
              <span>{segLabel(t, x.s)}</span> <b>{num(x.n)}</b> <span className="fv-muted">{pct(x.n, total)}%</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The legend for thin status bars in a table: every part, once. */
export function StatusKey({t, segs}: {t: T; segs: Segment[]}) {
  return (
    <ul className="fv-legend fv-legend-key" aria-label={t('firms.v.col_status')}>
      {segs.map((s) => (
        <li key={s}>
          <span className="fv-key" data-seg={s} aria-hidden="true" />
          <span>{segLabel(t, s)}</span>
        </li>
      ))}
    </ul>
  );
}

/** A thin bar inside a table cell or a list row (one value against the column's largest). */
export function InlineBar({value, max, tone}: {value: number; max: number; tone?: 'late' | 'muted'}) {
  const w = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  return <span className={'fv-ibar' + (tone ? ' is-' + tone : '')} aria-hidden="true">{w > 0 ? <span style={{width: w.toFixed(1) + '%'}} /> : null}</span>;
}

export type HRow = {key: string; label: string; href?: string | null; value: number; text: string; tone?: 'late' | 'muted'; attrs?: Record<string, string>; total?: boolean};
/** Ranked horizontal bars, one series in one colour, the value at the tip; rows are plain text (links where a page
 *  exists), so the chart reads without the bars. A `total` row (others, not named) is a figure under a rule, with no
 *  bar: it sums many and would flatten the ranked bars on the same scale. */
export function HBars({id, title, rows, max, note, scale}: {id: string; title: string; rows: HRow[]; max?: number; note?: React.ReactNode; scale?: 'pct'}) {
  if (!rows.length) return null;
  const top = max ?? Math.max(...rows.filter((r) => !r.total).map((r) => r.value), 0);
  return (
    <figure className="fv-fig" aria-labelledby={id} data-slot={'chart-' + id}>
      <figcaption id={id} className="fv-title">
        {title}
      </figcaption>
      <ul className={'fv-hbars' + (scale === 'pct' ? ' is-pct' : '')}>
        {rows.map((r) => (
          <li key={r.key} className={'fv-hrow' + (r.total ? ' is-total' : '')} {...r.attrs}>
            <span className="fv-hlabel">
              {r.href ? (
                <Link prefetch={false} href={r.href}>
                  {r.label}
                </Link>
              ) : (
                <span className={r.tone === 'muted' ? 'fv-muted' : undefined}>{r.label}</span>
              )}
            </span>
            <span className="fv-htrack" title={r.total ? undefined : `${r.label}: ${r.text}`}>
              {r.total ? null : <InlineBar value={r.value} max={top} tone={r.tone} />}
            </span>
            <span className="fv-hval">{r.text}</span>
          </li>
        ))}
      </ul>
      {note ? <p className="fv-note">{note}</p> : null}
    </figure>
  );
}

export type Col = {key: string; label: string; value: number; text?: string; tone?: 'late' | 'ontime'};
/** Columns over ordered categories (delay bands, years): one series; a column's colour changes only where it means a
 *  status (on time / past due). Responsive SVG: x in %, heights in px, so text never scales. A visually hidden table
 *  holds the same figures. */
export function Columns({id, title, cols, note, t, unit}: {id: string; title: string; cols: Col[]; note?: React.ReactNode; t: T; unit?: string}) {
  if (!cols.length || !cols.some((c) => c.value > 0)) return null;
  const H = 120;
  const top = Math.max(...cols.map((c) => c.value));
  const slot = 100 / cols.length;
  return (
    <figure className="fv-fig" aria-labelledby={id} data-slot={'chart-' + id}>
      <figcaption id={id} className="fv-title">
        {title}
      </figcaption>
      <div className="fv-cols">
        <svg className="fv-colsvg" width="100%" height={H + 18} aria-hidden="true" focusable="false">
          <line className="fv-axis" x1="0" x2="100%" y1={H + 17.5} y2={H + 17.5} />
          {cols.map((c, i) => {
            const h = top ? Math.max(c.value > 0 ? 2 : 0, Math.round((c.value / top) * H)) : 0;
            return (
              <svg key={c.key} x={(i * slot).toFixed(3) + '%'} width={slot.toFixed(3) + '%'} height={H + 18} overflow="visible">
                <title>{`${c.label}: ${c.text ?? num(c.value)}${unit ? ' ' + unit : ''}`}</title>
                {h > 0 ? (
                  <g className={'fv-col' + (c.tone ? ' is-' + c.tone : '')} transform={`translate(0 ${H + 17 - h})`}>
                    <svg x="50%" width="1" height={h} overflow="visible">
                      <rect x="-11" width="22" height={h} rx="4" />
                      <rect x="-11" y={Math.max(0, h - 4)} width="22" height={Math.min(4, h)} />
                    </svg>
                  </g>
                ) : null}
                <text className="fv-colval" x="50%" y={H + 13 - h} textAnchor="middle">
                  {c.text ?? num(c.value)}
                </text>
              </svg>
            );
          })}
        </svg>
        <ol className="fv-collabels" style={{gridTemplateColumns: `repeat(${cols.length}, minmax(0, 1fr))`}} aria-hidden="true">
          {cols.map((c) => (
            <li key={c.key}>{c.label}</li>
          ))}
        </ol>
      </div>
      <table className="sr-only">
        <caption>{t('firms.v.table_caption', {title})}</caption>
        <tbody>
          {cols.map((c) => (
            <tr key={c.key}>
              <th scope="row">{c.label}</th>
              <td>{(c.text ?? num(c.value)) + (unit ? ' ' + unit : '')}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {note ? <p className="fv-note">{note}</p> : null}
    </figure>
  );
}

export type Tile = {key: string; label: string; value: string | null; note?: string | null; tone?: 'late'};
/** Stat tiles: the headline numbers, each a label, a value and a short note. */
export function Tiles({t, tiles, label}: {t: T; tiles: Tile[]; label: string}) {
  const list = tiles.filter((x) => x.value !== undefined);
  if (!list.length) return null;
  return (
    <dl className="fv-tiles" aria-label={label} data-slot="tiles">
      {list.map((x) => (
        <div key={x.key} className="fv-tile" data-tile={x.key}>
          <dt>{x.label}</dt>
          <dd>
            <span className={'fv-tval' + (x.tone === 'late' ? ' is-late' : '') + (x.value === null ? ' is-none' : '')}>{x.value ?? t('firms.v.t_none')}</span>
            {x.note ? <span className="fv-tnote">{x.note}</span> : null}
          </dd>
        </div>
      ))}
    </dl>
  );
}
