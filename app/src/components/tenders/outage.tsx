'use client';
// The tender portals being down (contract 2.29: tenders/index.json portals[].outage, last_read). The language layouts
// put the portals that are down, with the day each was last read, in this context only while there are some
// (lib/tender-outage.ts), so a tender list can say when its open tenders were last read. Since contract 2.38 (issue
// #65) a tender whose closing date has passed is "Bids closed", whatever its portal last said: no "may have been
// extended" any more. Without the context (no outage, or an older export) everything reads as before.
import {createContext, useContext} from 'react';
import {useT} from '../i18n-client';
import {date} from '@/i18n';
import {OutageLine} from './outage-note';

/** portal key -> the day ("YYYY-MM-DD", IST) its tenders were last read, for each portal that is down */
export type TenderOutage = {out: Record<string, string>};

const Ctx = createContext<TenderOutage | null>(null);
export function TenderOutageProvider({value, children}: {value: TenderOutage; children: React.ReactNode}) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
export const useTenderOutage = () => useContext(Ctx);

/** The day a row's tenders were last read when its portal is down, else null. */
export const readOn = (o: TenderOutage | null, portal: string | null | undefined) => (o && portal ? o.out[portal] ?? null : null);

/** The day most of these rows were last read (the earlier one on a tie), counting the open rows of portals that are down. */
export function listRead(o: TenderOutage | null, rows: {portal: string | null; status: string}[]): string | null {
  const n = new Map<string, number>();
  for (const r of rows) {
    const d = r.status === 'live' ? readOn(o, r.portal) : null;
    if (d) n.set(d, (n.get(d) ?? 0) + 1);
  }
  let best: string | null = null;
  for (const [d, c] of n) if (best === null || c > n.get(best)! || (c === n.get(best)! && d < best)) best = d;
  return best;
}

/** One line over a tender list when some of its open tenders come from portals that are down. */
export function ListOutageNote({rows}: {rows: {portal: string | null; status: string}[]}) {
  const t = useT();
  const read = listRead(useTenderOutage(), rows);
  return read ? <OutageLine text={t('tenders.outage.list', {date: date(t, read)})} /> : null;
}
