// The pages around a highway project page, as plain links with words that say where they lead (docs/seo.md):
//   up        its corridor(s), its NH number's list, its state's hub and highway list, live tenders in its district
//   sideways  the other packages of its corridor (the nearest along the road), and other projects in the same
//             district (or, failing that, on the same NH in the same state)
// Drawn from lib/related-data.ts (worked out at build time); the words come from the page's `t`.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {num} from '@/i18n';
import type {ProjectView} from '@/lib/model';
import type {RelatedData, RelItem} from '@/lib/related-data';

/** An older register entry that says nothing but a name and a line on the map: no status, no date, no cost, no
 *  builder, no event, no tender. Kept for readers (lists and the map link it); `noindex`, so out of the sitemap. */
export const isThin = (p: ProjectView) =>
  !!p.older && p.status === 'unknown' && !p.cost.headline && !p.dates.loa && !p.dates.appointed && !p.dates.scheduled_completion && !p.dates.approved && !p.builder && !p.events_log?.length && !p.tenders?.length && !p.lead;

type Item = {href: string; label: string; note?: string | null};
function List({title, items}: {title: string; items: Item[]}) {
  if (!items.length) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul>
        {items.map((x) => (
          <li key={x.href}>
            <Link href={x.href}>{x.label}</Link>
            {x.note ? <span>{x.note}</span> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

const words = (t: T, x: RelItem): Item => {
  const params = x.params ? {...x.params, ...(x.params.n !== undefined ? {n: num(Number(x.params.n))} : {})} : undefined;
  let label = x.key ? t(x.key, params) : x.label ?? '';
  if (x.pkg) {
    const parts = [x.pkg.n ? t('related.package_n', {n: x.pkg.n}) : x.pkg.label, x.pkg.text].filter((y): y is string => !!y);
    label = parts.length ? parts.join(t('list.dot')) : x.label ?? '';
  }
  return {href: x.href, label, note: x.status ? t('status_short.' + x.status) : null};
};

/** Folded with the page's other extras: the links stay in the HTML (crawlers and readers who open it reach them),
 *  the words stay off the first reading. */
export function Related({data, t}: {data: RelatedData | null; t: T}) {
  if (!data) return null;
  const n = data.up.length + data.sisters.length + data.near.length;
  if (!n) return null;
  return (
    <details className="sec ev-fold" id="s-related" data-slot="related">
      <summary>
        <h2>{t('related.title')}</h2>
        <span className="ev-count">{num(n)}</span>
      </summary>
      <div className="f-fold-body f-related">
        <List title={t('related.up')} items={data.up.map((x) => words(t, x))} />
        <List title={t('related.sisters', {name: data.corridorName ?? ''})} items={data.sisters.map((x) => words(t, x))} />
        <List title={data.nearTitle ? t(data.nearTitle.key, data.nearTitle.params) : ''} items={data.near.map((x) => words(t, x))} />
      </div>
    </details>
  );
}
