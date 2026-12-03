// The notice for tenders read before the portals went down (contract 2.29). No hooks: the tender pages render it on the
// server, the lists in the browser (./outage.tsx). One quiet box (globals.css .notice-bar), the same in both themes.
import type {T} from '@/i18n';
import {date} from '@/i18n';
import type {TenderOutageInfo} from '@/lib/model-extra';

export function OutageLine({text, lead}: {text: string; lead?: string}) {
  return (
    <p className="notice-bar tn-outage" role="note" data-slot="tender-outage">
      {lead ? <b>{lead} </b> : null}
      {text}
    </p>
  );
}

/** Most of a page's tenders come from portals that are down (`info.tenders >= info.others`): the page gives their
 *  last-read date in place of today's. */
export const mostlyUnread = (info: TenderOutageInfo | null | undefined): info is TenderOutageInfo => !!info?.read && info.tenders >= info.others;

/** The tender pages' notice: why, the day we last read them, what it means; then how many of the page's tenders it
 *  covers, or when the others were read. */
export function OutageNotice({t, info}: {t: T; info: TenderOutageInfo}) {
  const most = info.tenders >= info.others;
  const tail = most
    ? info.others && info.others_read
      ? t('tenders.outage.others', {n: info.others, date: date(t, info.others_read)})
      : null
    : t('tenders.outage.part', {n: info.tenders});
  return <OutageLine lead={t('tenders.outage.' + (info.reason === 'unread' ? 'unread' : 'maintenance'))} text={[t('tenders.outage.body', {date: date(t, info.read)}), tail].filter(Boolean).join(' ')} />;
}

/** The page's as-of line (children), and under it the notice when there is one. One slot in the page, as the as-of line
 *  alone was, so the ids React gives the rest of the page (useId) stay what they were when no portal is down. */
export function WithOutage({t, info, children}: {t: T; info: TenderOutageInfo | null; children: React.ReactNode}) {
  return (
    <>
      {children}
      {info ? <OutageNotice t={t} info={info} /> : null}
    </>
  );
}
