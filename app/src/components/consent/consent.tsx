'use client';
// The consent banner for visitor statistics (src/lib/analytics.ts) and the ads on reading pages (src/lib/ads.ts).
// Rendered by the language layouts only when the build has a Google Analytics id or an AdSense client; until the
// reader taps Accept no Google Analytics code is loaded and the ads are non-personalised. Its words say which of the
// two the build has. Accept and Reject are the same size and weight. The footer's "Cookie settings" ("Cookie and ad
// settings" with ads) opens the banner again.
import {useEffect, useRef, useState} from 'react';
import {useT} from '../i18n-client';
import Link from '../link';
import {GA_ON, CONSENT_ON, getConsent, setConsent, resume, watchOutbound, CONSENT_OPEN, type Consent} from '@/lib/analytics';
import {ADS_ON} from '@/lib/ads';
import './consent.css';

/** The banner's words: statistics only (the keys as they were), ads only, or both. */
const K = GA_ON && ADS_ON
  ? {label: 'consent.both_label', text: 'consent.both_text', granted: 'consent.both_granted', denied: 'consent.both_denied'}
  : ADS_ON
    ? {label: 'consent.ads_label', text: 'consent.ads_text', granted: 'consent.ads_granted', denied: 'consent.ads_denied'}
    : {label: 'consent.label', text: 'consent.text', granted: 'consent.now_granted', denied: 'consent.now_denied'};
const SETTINGS = ADS_ON ? 'consent.settings_ads' : 'consent.settings';

export function ConsentBanner() {
  const t = useT();
  // In the page's HTML from the start, so a new visitor sees it with the first paint (it is often the largest block
  // of text on a phone screen: drawn late it would count as a slow page). A visitor who has already chosen never
  // sees it: the root layout's inline script puts the stored choice on <html data-consent> before anything is
  // painted, and consent.css hides the banner for it; after that this component takes it out of the page.
  const [open, setOpen] = useState(true);
  const [forced, setForced] = useState(false);
  const [choice, setChoice] = useState<Consent | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!CONSENT_ON) return;
    const c = getConsent();
    setChoice(c);
    if (c !== null) {
      setOpen(false);
      resume();
    }
    const reopen = () => {
      setChoice(getConsent());
      setForced(true);
      setOpen(true);
      setTimeout(() => box.current?.focus(), 0);
    };
    window.addEventListener(CONSENT_OPEN, reopen);
    const unwatch = watchOutbound();
    return () => {
      window.removeEventListener(CONSENT_OPEN, reopen);
      unwatch();
    };
  }, []);
  if (!CONSENT_ON || !open) return null;
  const pick = (v: Consent) => {
    setConsent(v);
    setChoice(v);
    document.documentElement.setAttribute('data-consent', v);
    setForced(false);
    setOpen(false);
  };
  return (
    <div className="consent" role="region" aria-label={t(K.label)} data-consent={choice ?? 'unset'} data-force={forced ? '' : undefined} ref={box} tabIndex={-1}>
      <div className="consent-in">
        <p className="consent-text">
          {t(K.text)}{' '}
          <Link href="/privacy/">{t('consent.more')}</Link>
        </p>
        {choice ? <p className="consent-now">{t(choice === 'granted' ? K.granted : K.denied)}</p> : null}
        <div className="consent-btns">
          <button type="button" className="btn consent-btn" data-consent-btn="reject" onClick={() => pick('denied')}>
            {t('consent.reject')}
          </button>
          <button type="button" className="btn consent-btn" data-consent-btn="accept" onClick={() => pick('granted')}>
            {t('consent.accept')}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Footer link (and the privacy page's button): open the banner again to change the choice. */
export function CookieSettings({className}: {className?: string}) {
  const t = useT();
  if (!CONSENT_ON) return null;
  return (
    <button type="button" className={className ?? 'foot-btn'} data-consent-open onClick={() => window.dispatchEvent(new Event(CONSENT_OPEN))}>
      {t(SETTINGS)}
    </button>
  );
}
