// Which tender portals are down, for the language layouts' TenderOutageProvider (components/tenders/outage.tsx):
// the portals the export marks (contract 2.29, portals[].outage + last_read). null when none is, or the export is older.
import {getTenders} from './data';
import type {TenderOutage} from '@/components/tenders/outage';

export function tenderOutage(): TenderOutage | null {
  const out: Record<string, string> = {};
  for (const p of getTenders()?.portals ?? []) if (p.outage && p.last_read) out[p.key] = p.last_read;
  return Object.keys(out).length ? {out} : null;
}
