// The official title as published, in small type under a readable one (contract 2.34): on the rows that have no
// Details panel (project tender histories, the long rows of metro / rail / corridor pages, the most-extended list), so
// it can be read on a phone too. Nothing when the row shows the official title itself.
import type {T} from '@/i18n';
import {officialIfRewritten, type TitlePlain} from './title';

export function OfficialLine({t, title, tp}: {t: T; title: string; tp?: TitlePlain | null}) {
  const official = officialIfRewritten(t, title, tp);
  if (!official) return null;
  return (
    <p className="official tn-official" data-slot="tender-official">
      <span>{t('tenders.detail.official_title')}</span> <span lang={/[\u0900-\u097F]/.test(official) ? 'hi' : 'en'}>{official}</span>
    </p>
  );
}
