// On every page shown in another language: the translation was made by a computer and may hold mistakes, the English
// page is the reference (`i18n.machine_notice`, docs/i18n/review-2026-11.md), with a link to the same page in English
// and one to the Tell-us form (on this page when it has one, else the About page's). Shared: server pages and the
// long-tail pages rendered in the browser.
import type {T} from '@/i18n';
import {withBase} from '../link';
import {ReportLink} from './report-link';

export function MachineNotice({t, path}: {t: T; path: string}) {
  if (t.locale === 'en') return null;
  const english = t.own('i18n.machine_english');
  return (
    <aside className="mt-notice" data-slot="machine-notice">
      <p>{t('i18n.machine_notice')}</p>
      <p className="mt-links">
        <a href={withBase(path)} hrefLang="en-IN" lang={english ? undefined : 'en-IN'} data-slot="mt-english">
          {t('i18n.machine_english')}
        </a>
        <span aria-hidden="true">{t('list.dot')}</span>
        <ReportLink fallback={t.href('/about/') + '#report'}>{t('about.report_title')}</ReportLink>
      </p>
    </aside>
  );
}
