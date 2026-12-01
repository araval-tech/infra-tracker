import {getT} from '@/i18n/server';
import {LocaleProvider} from '@/components/i18n-client';
import {GA_ON} from '@/lib/analytics';
import {ConsentBanner} from '@/components/consent/consent';
import {MapShell} from '@/components/shell/map-shell';

const t = getT('en');

// English pages, at the root of the site (/c/x/). The other languages: app/[lang]/layout.l10n.tsx.
export default function EnglishLayout({children}: {children: React.ReactNode}) {
  return (
    <>
      <a className="skip" href="#main">
        {t('site.skip')}
      </a>
      <LocaleProvider locale="en">
        {/* visitor statistics: only when the build has a Google Analytics id, and nothing loads before Accept.
            First in the page so a keyboard reaches Reject / Accept right after the skip link; it is drawn fixed
            at the bottom of the window, so its place here moves nothing. */}
        {GA_ON ? <ConsentBanner /> : null}
        {/* the living map: one map per page, owned here; pages ask for it with <MapSlot/> + useMapIntent */}
        <MapShell>{children}</MapShell>
      </LocaleProvider>
    </>
  );
}
