import {getT} from '@/i18n/server';
import {LocaleProvider} from '@/components/i18n-client';
import {CONSENT_ON} from '@/lib/analytics';
import {ConsentBanner} from '@/components/consent/consent';
import {MapShell} from '@/components/shell/map-shell';
import {TenderOutageProvider} from '@/components/tenders/outage';
import {tenderOutage} from '@/lib/tender-outage';

const t = getT('en');

// English pages, at the root of the site (/c/x/). The other languages: app/[lang]/layout.l10n.tsx.
export default function EnglishLayout({children}: {children: React.ReactNode}) {
  const outage = tenderOutage();
  return (
    <>
      <a className="skip" href="#main">
        {t('site.skip')}
      </a>
      <LocaleProvider locale="en">
        {/* visitor statistics and ads: only when the build has a Google Analytics id or an AdSense client; nothing of
            Google Analytics loads before Accept, and ads are non-personalised until then. First in the page so a keyboard reaches Reject / Accept right after the skip link; it is drawn fixed
            at the bottom of the window, so its place here moves nothing. */}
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
