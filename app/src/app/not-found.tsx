import Link from '@/components/link';
import {getT, DEFAULT_LOCALE} from '@/i18n/server';
import {SiteHeader} from '@/components/chrome';
import {NotFoundSearch} from '@/components/notfound/not-found-search';
import {LocaleProvider} from '@/components/i18n-client';
import {CONSENT_ON} from '@/lib/analytics';
import {ConsentBanner} from '@/components/consent/consent';
import '@/components/frame/frame.css';
import '@/components/hubs/pages.css';

const t = getT(DEFAULT_LOCALE);
export const metadata = {title: t('notfound.title')};

const LINKS: [string, string][] = [
  ['/highways/', 'nav.highways'],
  ['/metro/', 'nav.metro'],
  ['/rail/', 'nav.rail'],
  ['/tenders/', 'nav.tenders'],
  ['/highways/state-roads/', 'roads.title'],
  ['/changes/', 'nav.changes'],
  ['/glossary/', 'nav.glossary'],
];

export default function NotFound() {
  // the root layout carries no language of its own (app/(en)/layout.tsx and app/[lang]/ do): the 404 page brings the
  // same skip link, strings and consent banner as an English page
  return (
    <>
      <a className="skip" href="#main">
        {t('site.skip')}
      </a>
      <LocaleProvider locale="en">
      {CONSENT_ON ? <ConsentBanner /> : null}
      <div className="frame nf-frame">
      <SiteHeader t={t} />
      {/* old corridor ids (/p/corridor-<slug>/) moved to /c/<slug>/: hosts without public/_redirects land here */}
      <script dangerouslySetInnerHTML={{__html: "var m=/\\/p\\/corridor-([^/]+)\\/?$/.exec(location.pathname);if(m)location.replace(location.pathname.replace(/\\/p\\/corridor-[^/]+\\/?$/,'/c/'+m[1]+'/')+location.search)"}} />
      <main id="main" className="prose nf" data-slot="not-found">
        {/* the road's kilometre stone, where the road ran out; the title morphs in from the page left (page-title) */}
        <div className="nf-top">
          <div className="nf-stone" aria-hidden="true">
            404
            <small>{t('w2h.nf.stone')}</small>
          </div>
          <div className="f-title">
            <h1>{t('notfound.title')}</h1>
          </div>
        </div>
        <p className="nf-body">{t('notfound.body')}</p>
        <NotFoundSearch />
        <h2>{t('notfound.browse')}</h2>
        <ul className="chips state-chips nf-links">
          {LINKS.map(([href, key]) => (
            <li key={href}>
              <Link prefetch={false} className="chip-btn" href={href}>
                {t(key)}
              </Link>
            </li>
          ))}
        </ul>
        <p>
          <Link prefetch={false} className="go-link" href="/">{t('notfound.home')}</Link>
        </p>
      </main>
      </div>
      </LocaleProvider>
    </>
  );
}
