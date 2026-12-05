// The site in another language: /hi/…, /bn/…, … (only the languages in NEXT_PUBLIC_LOCALES; the `.l10n.tsx` files
// under app/[lang]/ are routes only in a build that has one: next.config.ts, pageExtensions). Each page here is the
// English page's own code (app/(en)/…) rendered with the language's strings; which pages a language gets is decided
// by scripts/prepare-i18n.mjs (.data/i18n.json) within the file budget.
import type {Metadata} from 'next';
import '../indic.css';
import {getT, OTHER_LOCALES, LOCALE_INFO, isLocale, type Locale} from '@/i18n/server';
import {LocaleProvider} from '@/components/i18n-client';
import {CONSENT_ON} from '@/lib/analytics';
import {ConsentBanner} from '@/components/consent/consent';
import {MapShell} from '@/components/shell/map-shell';
import {TenderOutageProvider} from '@/components/tenders/outage';
import {tenderOutage} from '@/lib/tender-outage';

export const dynamicParams = false;
export function generateStaticParams() {
  return OTHER_LOCALES.map((lang) => ({lang}));
}

export async function generateMetadata({params}: {params: Promise<{lang: string}>}): Promise<Metadata> {
  const {lang} = await params;
  const t = getT(lang as Locale);
  return {
    title: {default: t('site.name'), template: `%s · ${t('site.name')}`},
    description: t('site.description'),
    openGraph: {siteName: t('site.name'), type: 'website', locale: LOCALE_INFO[lang as Locale].og},
  };
}

export default async function LanguageLayout({children, params}: {children: React.ReactNode; params: Promise<{lang: string}>}) {
  const {lang} = await params;
  const locale: Locale = isLocale(lang) ? lang : 'en';
  const t = getT(locale);
  const outage = tenderOutage();
  return (
    <>
      {/* the exported file already says so (scripts/postbuild.mjs); this covers `next dev` */}
      <script dangerouslySetInnerHTML={{__html: `document.documentElement.lang=${JSON.stringify(LOCALE_INFO[locale].tag)}`}} />
      <a className="skip" href="#main">
        {t('site.skip')}
      </a>
      <LocaleProvider locale={locale}>
        {CONSENT_ON ? <ConsentBanner /> : null}
        {/* the living map: one map per page, owned here; pages ask for it with <MapSlot/> + useMapIntent */}
        {/* while tender portals are down (contract 2.29): which ones, and when each was last read */}
        {outage ? (
          <TenderOutageProvider value={outage}>
            <MapShell>{children}</MapShell>
          </TenderOutageProvider>
        ) : (
          <MapShell>{children}</MapShell>
        )}
      </LocaleProvider>
    </>
  );
}
