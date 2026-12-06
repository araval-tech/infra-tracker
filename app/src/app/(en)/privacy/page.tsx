import type {Metadata} from 'next';
import {date} from '@/i18n';
import {rich} from '@/components/rich';
import {getSummary, getMeta} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {PageFrame, PageHead, NextSteps} from '@/components/frame/frame';
import {GA_ON, CONSENT_ON} from '@/lib/analytics';
import {ADS_ON} from '@/lib/ads';
import {SUPPORT_ON} from '@/lib/support';
import {CookieSettings} from '@/components/consent/consent';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import '@/components/hubs/pages.css';

// What the site collects, in plain words (docs/analytics.md). The Google Analytics part matches src/lib/analytics.ts
// and the advertising part src/lib/ads.ts (which pages, when ads are personalised): change one, change the other, and
// move UPDATED.
const t = pageT;
const UPDATED = '2026-12-06';
const EMAIL = 'contact@araval.in';
// the links AdSense's required privacy content names (support.google.com/adsense/answer/1348695), and Google's list of
// the other ad companies AdSense lets serve ads (third-party ad serving is not turned off for this site: privacy.ads_7)
const ADS_SETTINGS = 'https://www.google.com/settings/ads';
const ADS_HOW = 'https://policies.google.com/technologies/partner-sites';
const ADS_VENDORS = 'https://support.google.com/adsense/answer/94149';
const ABOUTADS = 'https://www.aboutads.info/choices/';
const RAZORPAY_PRIVACY = 'https://razorpay.com/privacy/';
const ext = (href: string, key: string) => (
  <a href={href} target="_blank" rel="noopener noreferrer">
    {t(key)}
  </a>
);
/** "no ads" stays the promise of a build without them */
const LEAD = ADS_ON ? 'privacy.lead_ads' : 'privacy.lead';
const description = () => describe(t(LEAD), [t('privacy.stats_2')]);
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: [t('privacy.seo_title'), t('privacy.title')], description: description(), path: '/privacy/'});
}
/** a list of sentences (`privacy.stats_items`): the language's own, else English */
const items = (key: string): string[] => {
  const v = t.raw(key);
  return Array.isArray(v) ? (v as string[]) : [];
};

export default async function Privacy({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const s = getSummary();
  const meta = getMeta();
  return (
    <PageFrame here={here('/privacy/')} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/privacy/', name: t('privacy.title'), description: description()})}>
      <PageHead t={t} crumbs={[]} here={t('privacy.title')} title={t('privacy.title')} answer={[]} />
      <div className="f-prose" data-slot="privacy">
        <p className="f-lead">{t(LEAD)}</p>

        <h2 id="statistics">{t('privacy.stats_title')}</h2>
        {GA_ON ? null : (
          <p data-slot="stats-off">
            <b>{t('privacy.stats_off')}</b>
          </p>
        )}
        <p>{t('privacy.stats_1')}</p>
        <p>{t('privacy.stats_2')}</p>
        <p>{t('privacy.stats_3')}</p>
        <ul>
          {items('privacy.stats_items').map((x, i) => (
            <li key={i}>{x}</li>
          ))}
        </ul>
        <p>{t('privacy.stats_4')}</p>
        <p>{t('privacy.stats_5')}</p>

        <h2 id="ads">{t('privacy.ads_title')}</h2>
        {ADS_ON ? null : (
          <p data-slot="ads-off">
            <b>{t('privacy.ads_off')}</b>
          </p>
        )}
        <p>{t('privacy.ads_1')}</p>
        <p>{t('privacy.ads_2')}</p>
        <p>{t('privacy.ads_3')}</p>
        <p>{t('privacy.ads_4')}</p>
        <p data-slot="ads-vendors">
          {rich(t, 'privacy.ads_7', {
            vendors: ext(ADS_VENDORS, 'privacy.ads_vendors'),
            aboutads: (
              <a href={ABOUTADS} target="_blank" rel="noopener noreferrer">
                aboutads.info/choices
              </a>
            ),
          })}
        </p>
        <p>{t('privacy.ads_5')}</p>
        <p>
          {rich(t, 'privacy.ads_6', {
            settings: (
              <a href={ADS_SETTINGS} target="_blank" rel="noopener noreferrer">
                {t('privacy.ads_settings')}
              </a>
            ),
            how: (
              <a href={ADS_HOW} target="_blank" rel="noopener noreferrer">
                {t('privacy.ads_how')}
              </a>
            ),
          })}
        </p>

        <h2 id="withdraw">{t('privacy.withdraw_title')}</h2>
        {ADS_ON ? (
          <p>
            {t('privacy.withdraw_ads')} {GA_ON ? t('privacy.withdraw_ads_ga') + ' ' : ''}
            {t('privacy.withdraw_ads_2')}
          </p>
        ) : (
          <p>{t('privacy.withdraw_body')}</p>
        )}
        {CONSENT_ON ? (
          <p>
            <CookieSettings className="btn" />
          </p>
        ) : (
          <p>{t('privacy.withdraw_off')}</p>
        )}

        <h2 id="location">{t('privacy.location_title')}</h2>
        <p>{t('privacy.location_body')}</p>

        {/* only once contributions are open (src/lib/support.ts) */}
        {SUPPORT_ON ? (
          <>
            <h2 id="contributions">{t('privacy.contrib_title')}</h2>
            <p data-slot="contrib">{rich(t, 'privacy.contrib_body', {razorpay: ext(RAZORPAY_PRIVACY, 'privacy.contrib_link')})}</p>
          </>
        ) : null}

        <h2 id="tell-us">{t('privacy.tellus_title')}</h2>
        <p>{t('privacy.tellus_body')}</p>

        <h2 id="browser">{t('privacy.browser_title')}</h2>
        <p>{t('privacy.browser_body')}</p>

        <h2 id="hosting">{t('privacy.host_title')}</h2>
        <p>{t('privacy.host_body')}</p>
        {/* the shared-link counter (components/share-arrival.tsx, functions/api/hit.js) */}
        <p data-slot="shared-links">{t('privacy.shared_body')}</p>

        <h2 id="never">{t('privacy.not_title')}</h2>
        <ul>
          {items('privacy.not_items').map((x, i) => (
            <li key={i}>{x}</li>
          ))}
        </ul>

        <h2 id="contact">{t('privacy.contact_title')}</h2>
        <p>{rich(t, 'privacy.contact_body', {email: <a href={'mailto:' + EMAIL}>{EMAIL}</a>})}</p>
        <p>{t('privacy.updated', {date: date(t, UPDATED)})}</p>
      </div>
      <NextSteps t={t} items={[{href: '/about/', label: t('about.title')}, {href: '/', label: t('nav.home')}]} />
    </PageFrame>
  );
}
