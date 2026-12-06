// State highway and city road records as plain links (the static list pages): reachable without JavaScript.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {dots} from '@/i18n';
import type {RoadRow} from '@/lib/roads';
import {roadHref} from '@/lib/paths';
import {roadType, roadCost, roadPlace, kmText} from './labels';
import {BName} from '../lang/official';

export function RoadLinks({rows, t}: {rows: RoadRow[]; t: T}) {
  return (
    <ul className="b-list">
      {rows.map((r) => (
        <li key={r.id}>
          <Link className="b-row" href={roadHref(r.id)}>
            <BName t={t} name={r.n} />
            <span className="b-meta">
              <span className={r.late ? 'is-late' : undefined}>{dots(t, [r.sl ?? t('frame.not_known'), r.late ? t('browse.late_word') : null])}</span>
              {[roadType(t, r), roadPlace(r, false, t), kmText(t, r.km), roadCost(t, r)].filter(Boolean).map((x) => t('list.dot') + x)}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
