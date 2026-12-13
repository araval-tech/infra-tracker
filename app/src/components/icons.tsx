// One authored icon set: 24px grid, 1.75 stroke, round joins.
import type {StatusKey} from '@/lib/status';

type P = {className?: string; title?: string};
const base = {width: 24, height: 24, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.75, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const};
const svg = (children: React.ReactNode, {className, title}: P) => (
  <svg {...base} className={className} aria-hidden={title ? undefined : true} role={title ? 'img' : undefined}>
    {title ? <title>{title}</title> : null}
    {children}
  </svg>
);

export const SearchIcon = (p: P) => svg(<><circle cx="10.5" cy="10.5" r="6.5" /><path d="m15.5 15.5 5 5" /></>, p);
export const ArrowLeft = (p: P) => svg(<path d="M19 12H5m6-6-6 6 6 6" />, p);
export const ArrowRight = (p: P) => svg(<path d="M5 12h14m-6-6 6 6-6 6" />, p);
export const External = (p: P) => svg(<><path d="M14 4h6v6" /><path d="M20 4 11 13" /><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></>, p);
export const Chevron = (p: P) => svg(<path d="m6 9 6 6 6-6" />, p);
export const Close = (p: P) => svg(<path d="M6 6l12 12M18 6 6 18" />, p);
export const Sun = (p: P) => svg(<><circle cx="12" cy="12" r="4" /><path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4" /></>, p);
export const Moon = (p: P) => svg(<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />, p);
export const Auto = (p: P) => svg(<><circle cx="12" cy="12" r="8" /><path d="M12 4v16" /><path d="M12 4a8 8 0 0 1 0 16Z" fill="currentColor" stroke="none" /></>, p);
export const Info = (p: P) => svg(<><circle cx="12" cy="12" r="9" /><path d="M12 11v5" /><path d="M12 7.5v.01" /></>, p);
export const Alert = (p: P) => svg(<><path d="M12 3.5 2.8 19.5h18.4L12 3.5Z" /><path d="M12 10v4.5" /><path d="M12 17.2v.01" /></>, p);
export const Reset = (p: P) => svg(<><path d="M4 12a8 8 0 1 0 2.4-5.7" /><path d="M4 4v4h4" /></>, p);
export const India = (p: P) => svg(<><path d="M4 9.5 9 4l3 2 4-1 2 3-3 3 2 3-5 7-3-6-4-2 2-2.5Z" /></>, p);
export const Link = (p: P) => svg(<><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" /><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" /></>, p);
export const Check = (p: P) => svg(<path d="m5 12.5 4.5 4.5L19 7.5" />, p);
export const Chat = (p: P) => svg(<><path d="M4.5 19.5 6 15.6A7.8 7.8 0 1 1 9 18.6l-4.5.9Z" /><path d="M9.5 9.2c.2 2.6 2.7 5 5.3 5.3l1-1.5-2-1-1 .7a3.3 3.3 0 0 1-1.6-1.6l.7-1-1-2-1.4 1.1Z" fill="currentColor" stroke="none" /></>, p);
export const Layers = (p: P) => svg(<><path d="m12 4 8.5 4.5L12 13 3.5 8.5 12 4Z" /><path d="m3.5 13 8.5 4.5 8.5-4.5" /></>, p);
export const Plus = (p: P) => svg(<path d="M12 5v14M5 12h14" />, p);
export const Minus = (p: P) => svg(<path d="M5 12h14" />, p);
/** "Show the whole route": a route between its two ends (it once had the full-screen corners, and was taken for that) */
export const Fit = (p: P) => svg(<><circle cx="5.5" cy="17.5" r="2" /><circle cx="18.5" cy="6.5" r="2" /><path d="M7.3 16.4c2.4-1 2.2-4.4 4.7-4.4s2.3-3.4 4.7-4.4" /></>, p);
/** the map full screen, and back */
export const FullScreen = (p: P) => svg(<path d="M4 9V5a1 1 0 0 1 1-1h4M15 4h4a1 1 0 0 1 1 1v4M20 15v4a1 1 0 0 1-1 1h-4M9 20H5a1 1 0 0 1-1-1v-4" />, p);
export const FullScreenExit = (p: P) => svg(<path d="M9 4v4a1 1 0 0 1-1 1H4M15 4v4a1 1 0 0 0 1 1h4M20 15h-4a1 1 0 0 0-1 1v4M4 15h4a1 1 0 0 1 1 1v4" />, p);
/** a map's key: rows of a mark and its words */
export const KeyList = (p: P) => svg(<path d="M4 7h3M4 12h3M4 17h3M10.5 7H20M10.5 12H20M10.5 17H20" />, p);
export const Pin = (p: P) => svg(<><path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 1 1 13 0c0 5-6.5 11-6.5 11Z" /><circle cx="12" cy="10" r="2.3" /></>, p);

/** Status glyphs: identity is never colour alone. */
export function StatusIcon({s, className, title}: {s: StatusKey; className?: string; title?: string}) {
  const p = {className, title};
  switch (s) {
    case 'uc_late':
      return svg(<><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /><path d="M19.5 3.5v3" strokeWidth={2.2} /></>, p);
    case 'uc_on_time':
      return svg(<><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></>, p);
    case 'open_pending':
      return svg(<><path d="M5 20 9 4M19 20 15 4" /><path d="M12 6v2.5M12 11v2.5M12 16v2.5" /></>, p);
    case 'completed':
      return svg(<><circle cx="12" cy="12" r="8.5" /><path d="m8 12.3 2.8 2.7L16 9.5" /></>, p);
    case 'awarded':
      return svg(<><circle cx="12" cy="12" r="8.5" strokeDasharray="3 2.6" /><path d="M9 12h6" /></>, p);
    case 'approved':
      return svg(<circle cx="12" cy="12" r="8.5" strokeDasharray="3 2.6" />, p);
    case 'terminated':
      return svg(<><circle cx="12" cy="12" r="8.5" /><path d="m6 18 12-12" /></>, p);
    case 'work_done':
      return svg(<><circle cx="12" cy="12" r="8.5" strokeDasharray="3 2.6" /><path d="m8 12.3 2.8 2.7L16 9.5" /></>, p);
    default:
      return svg(<><circle cx="12" cy="12" r="8.5" /><path d="M9.8 9.5a2.3 2.3 0 1 1 3 2.2c-.6.3-.8.7-.8 1.3" /><path d="M12 16.3v.01" /></>, p);
  }
}

/** Line swatch matching the map's encoding for each status. */
export function Swatch({s, className = 'sw'}: {s: StatusKey; className?: string}) {
  const st: Record<StatusKey, {c: string; w: number; dash?: string; op?: number}> = {
    uc_late: {c: 'var(--late)', w: 4},
    uc_on_time: {c: 'var(--ontime)', w: 3},
    open_pending: {c: 'var(--open)', w: 3},
    completed: {c: 'var(--done)', w: 2.5},
    awarded: {c: 'var(--notstarted)', w: 2.5, dash: '7 4'},
    approved: {c: 'var(--notstarted-2)', w: 2.5, dash: '3 4'},
    terminated: {c: 'var(--notstarted)', w: 2.5, dash: '0.5 4.5'},
    unknown: {c: 'var(--notstarted-2)', w: 2, dash: '0.5 3.5'},
    work_done: {c: 'var(--done)', w: 3.5},
  };
  const v = st[s];
  return (
    <svg className={className} viewBox="0 0 30 10" aria-hidden="true">
      <line x1="3" y1="5" x2="27" y2="5" stroke={v.c} strokeWidth={v.w} strokeDasharray={v.dash} strokeLinecap="round" />
    </svg>
  );
}

export function BrandMark({className = 'brand-mark'}: {className?: string}) {
  return (
    <svg className={className} viewBox="0 0 26 32" aria-hidden="true">
      <path d="M2 30V12C2 6 7 1.5 13 1.5S24 6 24 12v18Z" fill="var(--surface)" stroke="var(--ink)" strokeWidth="1.6" />
      <path d="M2.8 12.5C2.8 6.6 7.4 2.3 13 2.3s10.2 4.3 10.2 10.2Z" fill="var(--cap)" />
      <path d="M2 12.5h22" stroke="var(--ink)" strokeWidth="1.6" />
      <path d="M8 23.5h10M8 19h10" stroke="var(--ink)" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}
