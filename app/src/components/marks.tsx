// Page marks: the NH kilometre stone (highways and corridors), a metro roundel in the line's colour, a rail mark.
import type {T} from '@/i18n';

export function NhStone({nh, t}: {nh: string | undefined; t: T}) {
  const label = nh ? nh.replace(/^NH[-\s]*/i, '').replace(/^NE[-\s]*/i, 'NE-') : undefined;
  const long = !!label && label.length > 3;
  return (
    <svg className="nh-stone" viewBox="0 0 56 70" role="img" aria-label={label ? t('card.nh', {nh: label}) : t('card.nh_mark')}>
      <path className="body" d="M3 68V24C3 11 14 2 28 2s25 9 25 22v44Z" />
      <path className="cap" d="M3.8 25C3.8 12 14.5 2.8 28 2.8S52.2 12 52.2 25Z" />
      <path className="capline" d="M3 25h50" />
      <text x="28" y="19" textAnchor="middle" fontSize="12">
        {label?.startsWith('NE-') ? 'NE' : t('card.nh_mark')}
      </text>
      <text x="28" y={long ? 50 : 52} textAnchor="middle" fontSize={long ? 15 : 21}>
        {label ? label.replace(/^NE-/, '') : '—'}
      </text>
    </svg>
  );
}

export function MetroMark({colour, label}: {colour: string | null; label: string}) {
  return (
    <svg className="metro-mark" viewBox="0 0 56 56" role="img" aria-label={label}>
      <circle cx="28" cy="28" r="24" fill="var(--surface)" stroke={colour ?? 'var(--metro-neutral)'} strokeWidth="7" />
      <path d="M17 36V20l11 10 11-10v16" fill="none" stroke="var(--ink)" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function RailMark({label}: {label: string}) {
  return (
    <svg className="metro-mark" viewBox="0 0 56 56" role="img" aria-label={label}>
      <rect x="4" y="4" width="48" height="48" rx="12" fill="var(--surface)" stroke="var(--rail)" strokeWidth="3" />
      <path d="M21 14 15 42M35 14l6 28" stroke="var(--ink)" strokeWidth="2.6" strokeLinecap="round" />
      <path d="M19 21h18M17.6 28h20.8M16.2 35h23.6" stroke="var(--ink)" strokeWidth="2.6" strokeLinecap="round" />
    </svg>
  );
}

/** State highways and city roads: the same kilometre stone with its own cap ("SH", "City") and the SH number, if any. */
export function RoadMark({cap, n, label}: {cap: string; n?: string | null; label: string}) {
  const long = !!n && n.length > 3;
  return (
    <svg className="nh-stone" viewBox="0 0 56 70" role="img" aria-label={label}>
      <path className="body" d="M3 68V24C3 11 14 2 28 2s25 9 25 22v44Z" />
      <path className="cap" d="M3.8 25C3.8 12 14.5 2.8 28 2.8S52.2 12 52.2 25Z" />
      <path className="capline" d="M3 25h50" />
      <text x="28" y="19" textAnchor="middle" fontSize={cap.length > 2 ? 10 : 12}>
        {cap}
      </text>
      <text x="28" y={long ? 50 : 52} textAnchor="middle" fontSize={long ? 15 : 21}>
        {n || '—'}
      </text>
    </svg>
  );
}
