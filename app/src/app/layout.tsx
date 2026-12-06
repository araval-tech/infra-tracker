import type {Metadata, Viewport} from 'next';
import './globals.css';
import './living.css';
import './shell.css';
import {getT, DEFAULT_LOCALE} from '@/i18n/server';
import {themeScript} from '@/lib/theme-script';
import {vtScript} from '@/lib/vt-script';
import {SITE_URL} from '@/lib/paths';
import {CONSENT_ON, CONSENT_SCRIPT} from '@/lib/analytics';
import {ADS_ON, ADS_SCRIPT} from '@/lib/ads';
import {ShareArrival} from '@/components/share-arrival';

const t = getT(DEFAULT_LOCALE);

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL || 'http://localhost:4173'),
  title: {default: t('site.name'), template: `%s · ${t('site.name')}`},
  description: t('site.description'),
  openGraph: {siteName: t('site.name'), type: 'website', locale: 'en_IN'},
  // favicon.ico for browsers and crawlers that want one (sized 32x32 so browsers that read SVG still pick icon.svg),
  // a 180 px PNG for iOS home screens; scripts/favicon.mjs draws both from icon.svg
  icons: {
    icon: [
      {url: (process.env.NEXT_PUBLIC_BASE_PATH ?? '') + '/favicon.ico', sizes: '32x32'},
      {url: (process.env.NEXT_PUBLIC_BASE_PATH ?? '') + '/icon.svg', type: 'image/svg+xml'},
    ],
    apple: [{url: (process.env.NEXT_PUBLIC_BASE_PATH ?? '') + '/apple-touch-icon.png', sizes: '180x180'}],
  },
  // AdSense site verification only: a meta tag, no script, no cookie, no ad (docs/analytics.md, "Ads")
  other: {'google-adsense-account': 'ca-pub-1206272920497963'},
};

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  // the bar and the phone tab bar keep to the safe areas themselves (env(safe-area-inset-*), shell.css)
  viewportFit: 'cover',
  themeColor: [
    {media: '(prefers-color-scheme: light)', color: '#f5f2e4'},
    {media: '(prefers-color-scheme: dark)', color: '#0e0f0d'},
  ],
};

// The one document shell. Its lang is English; a page in another language (app/[lang]/) gets its own on <html> in the
// exported file (scripts/postbuild.mjs writes lang="hi-IN" into every file under out/hi/; the [lang] layout also sets
// it while the page loads, for `next dev`). The skip link, the language's strings and the consent banner come from
// the language's layout: app/(en)/layout.tsx for English, app/[lang]/layout.l10n.tsx for the others.
export default function RootLayout({children}: {children: React.ReactNode}) {
  return (
    <html lang="en-IN" dir="ltr" suppressHydrationWarning>
      <head>
        {/* a page's address never travels further than the site's own origin: the next page, Google Analytics and the
            ad script see "https://kaamchaluhai.in/" as the referrer, never "/tenders/?q=…" or "/?place=…" (the same
            policy is in public/_headers; docs/analytics.md) */}
        <meta name="referrer" content="strict-origin" />
        <script dangerouslySetInnerHTML={{__html: themeScript}} />
        <script dangerouslySetInnerHTML={{__html: vtScript}} />
        {/* the visitor's stored Accept / Reject, known before the first paint (see components/consent) */}
        {CONSENT_ON ? <script dangerouslySetInnerHTML={{__html: CONSENT_SCRIPT}} /> : null}
        {/* ads (src/lib/ads.ts): on the reading pages in AD_PAGES only, non-personalised unless the stored choice is
            Accept, and the ad script itself added after the page has loaded */}
        {ADS_ON ? <script dangerouslySetInnerHTML={{__html: ADS_SCRIPT}} /> : null}
      </head>
      <body>
        {children}
        {/* a visit through a shared link (?via=wa / ?via=link): counted once per day and page, then the tag leaves the
            address bar (components/share-arrival.tsx); renders nothing */}
        <ShareArrival />
      </body>
    </html>
  );
}
