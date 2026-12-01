// A part-to-whole bar of the map's statuses (server component; hubs.css): one segment per status in the map's own
// colours, each named with its count in the legend beside it (status is never colour alone). Its motion (a wipe
// as it comes into view) is hub-motion.tsx's.
import type {T} from '@/i18n';
import {num} from '@/i18n';
import type {StatusKey} from '@/lib/status';

// the order keeps neighbours apart for colour-blind readers (as components/firms/viz.tsx SEGMENTS)
const ORDER: StatusKey[] = ['uc_late', 'uc_on_time', 'open_pending', 'awarded', 'completed', 'work_done', 'terminated', 'approved', 'unknown'];

export function StatusStrip({t, counts, label}: {t: T; counts: Partial<Record<StatusKey, number>>; label: string}) {
  const segs = ORDER.map((s) => ({s, n: counts[s] ?? 0})).filter((x) => x.n > 0);
  const total = segs.reduce((a, x) => a + x.n, 0);
  if (!total) return null;
  const words = segs.map((x) => `${t('status_short.' + x.s)} ${num(x.n)}`).join(t('list.dot'));
  return (
    <div className="fv-status hb-strip" data-slot="status-bar">
      <div className="fv-seg" role="img" aria-label={label + ': ' + words}>
        {segs.map((x) => (
          <span key={x.s} className="fv-part" data-st={x.s} style={{flexGrow: x.n}} title={`${t('status_short.' + x.s)}: ${num(x.n)}`} />
        ))}
      </div>
      <ul className="fv-legend">
        {segs.map((x) => (
          <li key={x.s}>
            <span className="fv-key" data-st={x.s} aria-hidden="true" />
            <span>{t('status_short.' + x.s)}</span> <b>{num(x.n)}</b>
          </li>
        ))}
      </ul>
    </div>
  );
}
