// The cards a map tap opens (home, corridor, metro, rail and project pages): one shell with a close button that sits
// above the card's own link, and the small cards for metro / rail lines and stations.
import Link from '@/components/link';
import type {T} from '@/i18n';
import type {PickInfo} from './india-map';
import {MetroChip, RailChip, StatusChip} from '../ui';
import {STATUS_KEYS} from '@/lib/status';
import {Close, ArrowRight} from '../icons';
import {metroHref, railHref, roadHref} from '@/lib/paths';

const RAIL_STATUS = ['under_construction', 'partly_commissioned', 'sanctioned', 'commissioned', 'not_published'];

export function CardShell({onClose, t, children}: {onClose: () => void; t: T; children: React.ReactNode}) {
  return (
    <>
      {children}
      <button type="button" className="icon-btn pop-close" onClick={onClose} aria-label={t('map.card_close')} title={t('map.card_close')}>
        <Close />
      </button>
    </>
  );
}

/** A metro, Namo Bharat or rail line tapped on the map: status, name, and a link to its page. */
export function LineCard({info, t}: {info: PickInfo; t: T}) {
  const metro = info.kind === 'metro';
  return (
    <Link prefetch={false} className="pcard" href={metro ? metroHref(info.id) : railHref(info.id)}>
      <div className="pcard-top">
        {metro ? <MetroChip status={String(info.status)} late={!!info.late} t={t} /> : <RailChip status={RAIL_STATUS[Number(info.status)] ?? 'not_published'} late={!!info.late} t={t} short />}
      </div>
      <h3>{t.named(info.name)}</h3>
      <span className="pcard-go">
        {metro ? (info.city ? t.place(info.city) : t('search.type.metro')) : t('search.type.rail')}
        <ArrowRight />
      </span>
    </Link>
  );
}

/** A state highway or city road work tapped on the map: status, name, and a link to its page. */
export function StateRoadCard({info, t}: {info: PickInfo; t: T}) {
  const s = STATUS_KEYS[Number(info.status)] ?? 'unknown';
  return (
    <Link prefetch={false} className="pcard" href={roadHref(info.id)}>
      <div className="pcard-top">
        <StatusChip s={s} t={t} short label={info.label || undefined} />
      </div>
      <h3>{t.named(info.name)}</h3>
      <span className="pcard-go">
        {t('roads.title')}
        <ArrowRight />
      </span>
    </Link>
  );
}

/** A station: its name and the lines it serves (each a link to the line's page). */
export function StationCard({info, t, hasPage}: {info: PickInfo; t: T; hasPage?: (id: string) => boolean}) {
  const lines = info.lines ?? [];
  return (
    <div className="pcard stn-card">
      <p className="pcard-kind">{info.open === false ? t('map.station_planned') : t('map.station')}</p>
      <h3>{info.name}</h3>
      {lines.length ? (
        <ul className="stn-lines" aria-label={t('map.station_lines')}>
          {lines.map((l) => (
            <li key={l.id + l.name}>
              <i style={{background: l.colour || 'var(--metro-neutral)'}} aria-hidden="true" />
              {l.id && (!hasPage || hasPage(l.id)) ? (
                <Link prefetch={false} href={metroHref(l.id)}>
                  {t.named(l.name)}
                </Link>
              ) : (
                <span>{t.named(l.name)}</span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="note">{t('map.station_lines_unknown')}</p>
      )}
    </div>
  );
}
