'use client';
// The consent banner for visitor statistics (src/lib/analytics.ts). Rendered by the root layout only when the build
// has a Google Analytics id; until the reader taps Accept nothing is loaded and no cookie is set.
// Accept and Reject are the same size and weight. The footer's "Cookie settings" opens the banner again.
import {useEffect, useRef, useState} from 'react';
import {useT} from '../i18n-client';
import Link from '../link';
import {GA_ON, getConsent, setConsent, resume, watchOutbound, CONSENT_OPEN, type Consent} from '@/lib/analytics';
import './consent.css';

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
    if (!GA_ON) return;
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
  if (!GA_ON || !open) return null;
  const pick = (v: Consent) => {
    setConsent(v);
    setChoice(v);
    document.documentElement.setAttribute('data-consent', v);
    setForced(false);
    setOpen(false);
  };
  return (
    <div className="consent" role="region" aria-label={t('consent.label')} data-consent={choice ?? 'unset'} data-force={forced ? '' : undefined} ref={box} tabIndex={-1}>
      <div className="consent-in">
        <p className="consent-text">
          {t('consent.text')}{' '}
          <Link href="/privacy/">{t('consent.more')}</Link>
        </p>
        {choice ? <p className="consent-now">{t(choice === 'granted' ? 'consent.now_granted' : 'consent.now_denied')}</p> : null}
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
  if (!GA_ON) return null;
  return (
    <button type="button" className={className ?? 'foot-btn'} data-consent-open onClick={() => window.dispatchEvent(new Event(CONSENT_OPEN))}>
      {t('consent.settings')}
    </button>
  );
}
