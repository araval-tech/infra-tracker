// The outer shell every page shares (docs/redesign/shell.md): the top bar, the phone tab bar and the colophon strip
// at the end of the sheet. Server markup; the bar's working parts are small client islands (./shell/bar.tsx).
//
//   top bar        milestone stone + wordmark · the section switcher (the current section a filled pill) · search ·
//                  language and Night | Field Atlas (behind one compact control below 1024 px) · a hairline under it
//                  that shows the sheet's reading progress (or the map's opening while it plays)
//   phone tab bar  ≤ 720 px: the sections move to the bottom of the screen, icons and short names
//   colophon       the old footer's links and notes as one slim strip, with the data's date
//
// The current section is marked twice: aria-current from the page's own path (here.path), and html[data-sec] from
// the address before the first paint (lib/vt-script.ts), which draws the pill and names it for view transitions.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {date} from '@/i18n';
import {REPO_URL} from '@/lib/paths';
import {CONSENT_ON} from '@/lib/analytics';
import {SUPPORT_ON} from '@/lib/support';
import {SECTIONS, NEWS_ON, sectionOf, type Sec} from '@/lib/sections';
import {CookieSettings} from './consent/consent';
import type {MenuItem} from './lang/lang-menu';
import {ReportLink} from './lang/report-link';
import {SearchButton, BarTools} from './shell/bar';

/** What a page tells the header about itself (lib/lang-links.ts `here()`): its English path and the language links. */
export type HereProps = {path: string; langs: MenuItem[]};

/** The NH kilometre stone of the concept (kilometre zero): the brand mark. */
export function StoneMark({className = 'stone-mark'}: {className?: string}) {
  return (
    <svg className={className} viewBox="0 0 56 70" aria-hidden="true">
      <path className="st-body" d="M3 68V24C3 11 14 2 28 2s25 9 25 22v44Z" />
      <path className="st-cap" d="M3.8 25C3.8 12 14.5 2.8 28 2.8S52.2 12 52.2 25Z" />
      <path className="st-line" d="M3 25h50" />
      <text x="28" y="19" textAnchor="middle" fontSize="12">
        NH
      </text>
      <text x="28" y="53" textAnchor="middle" fontSize="21">
        0
      </text>
    </svg>
  );
}

const ICON: Record<Sec, React.ReactNode> = {
  highways: <path d="M5.5 21 9.6 3M18.5 21 14.4 3M12 5.5v2M12 10.5v2.5M12 16.5v3" />,
  metro: (
    <>
      <rect x="6" y="3" width="12" height="14" rx="3.2" />
      <path d="M6 10.5h12M9.4 14h.01M14.6 14h.01M8.5 21l1.8-4M15.5 21l-1.8-4" />
    </>
  ),
  rail: <path d="M8.6 3 6.4 21M15.4 3l2.2 18M8 7.5h8M7.5 12h9M7 16.5h10" />,
  tenders: (
    <>
      <path d="M7 3h7.5L19 7.5V21H7Z" />
      <path d="M14.5 3v4.5H19M10 12h6M10 16h6" />
    </>
  ),
  firms: <path d="M4 21V9.5l6-3V21M10 21V3.5l10 4V21M2.5 21h19M13.5 10.5h3M13.5 14h3M13.5 17.5h3" />,
  news: (
    <>
      <path d="M4 5.5h13V19a1.5 1.5 0 0 1-1.5 1.5H5.5A1.5 1.5 0 0 1 4 19Z" />
      <path d="M17 9h3v10a1.5 1.5 0 0 1-3 0M7 9h7M7 12.5h7M7 16h4" />
    </>
  ),
};
function SecIcon({sec}: {sec: Sec}) {
  return (
    <svg className="seg-ico" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      {ICON[sec]}
    </svg>
  );
}

function Sections({t, here, className}: {t: T; here?: HereProps; className: string}) {
  const cur = here ? sectionOf(here.path) : null;
  // News only while there are approved articles (the news export's count, read at build time)
  const shown = NEWS_ON ? SECTIONS : SECTIONS.filter((s) => s.sec !== 'news');
  return (
    <nav className={className} aria-label={t('nav.label')} data-n={shown.length}>
      <ul>
        {shown.map((s) => {
          const label = t(s.label);
          const title = t(s.title);
          return (
            <li key={s.sec}>
              <Link prefetch={false} className="seg" data-sec={s.sec} href={s.href} title={title !== label ? title : undefined} aria-current={cur === s.sec ? (here?.path === s.href ? 'page' : 'true') : undefined}>
                <span className="seg-pill" aria-hidden="true" />
                <SecIcon sec={s.sec} />
                <span className="seg-lab">{label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

export function SiteHeader({t, here}: {t: T; here?: HereProps}) {
  return (
    <>
      <header className="site-head">
        <div className="bar-in">
          <Link prefetch={false} className="brand" href="/">
            <StoneMark className="stone-mark brand-mark" />
            <span className="wordmark">{t('site.name')}</span>
          </Link>
          <Sections t={t} here={here} className="sec-switch" />
          <div className="bar-tools">
            <SearchButton />
            <BarTools langs={here?.langs ?? []} about="/about/" />
          </div>
        </div>
        {/* reading progress of the sheet; the map's opening while it plays (shell.css) */}
        <div className="bar-film" aria-hidden="true">
          <i />
        </div>
      </header>
      {/* phones: the same sections at the bottom of the screen (shell.css shows one of the two) */}
      <Sections t={t} here={here} className="tab-bar" />
    </>
  );
}

/** The header (no machine-translation notice: removed on the owner's request, 06-Dec-2026). */
export function SiteTop({t, here}: {t: T; here?: HereProps}) {
  return (
    <>
      <SiteHeader t={t} here={here} />
    </>
  );
}

/** The colophon strip at the end of the sheet: who we are, the data's date, and the links no page body carries. */
export function SiteFooter({t, asOf, fixture}: {t: T; asOf: string; fixture: boolean; noRoute?: number}) {
  return (
    <footer className="site-foot">
      <div className="foot-top">
        <p className="foot-who">
          <StoneMark className="stone-mark foot-mark" />
          <span>{t('site.footer')}</span>
        </p>
        {asOf ? (
          <p className="foot-asof" data-slot="data-asof">
            <span>{t('w2s.foot.asof', {date: date(t, asOf)})}</span>
          </p>
        ) : null}
      </div>
      {/* map credits ride on each map's own attribution line; the full map notice is on the About page */}
      {fixture ? <p className="foot-note">{t('site.fixture_note', {date: date(t, asOf)})}</p> : null}
      {/* the sections are in the bar (and the phone tab bar); the strip keeps what no page body links */}
      <nav className="foot-nav" aria-label={t('w2s.foot.links')}>
        <p className="foot-links">
          <Link prefetch={false} href="/about/">{t('site.about')}</Link>
          <Link prefetch={false} href="/glossary/">{t('nav.glossary')}</Link>
          <Link prefetch={false} href="/agencies/">{t('firms.nav_agencies')}</Link>
          <Link prefetch={false} href="/builders/">{t('firms.nav_builders')}</Link>
          {/* this page's own report form when it has one, else the About page's */}
          <ReportLink fallback={t.href('/about/') + '#report'} slot="foot-report">
            {t('about.report_title')}
          </ReportLink>
          <a href={REPO_URL} target="_blank" rel="noopener noreferrer" data-slot="foot-github">{t('site.github')}</a>
          {/* contributions (src/lib/support.ts): only once the build has a payment page to send them to */}
          {SUPPORT_ON ? (
            <Link prefetch={false} href="/support/" data-slot="foot-support">
              {t('support.link')}
            </Link>
          ) : null}
          <Link prefetch={false} href="/privacy/">{t('privacy.link')}</Link>
          {CONSENT_ON ? <CookieSettings /> : null}
        </p>
      </nav>
    </footer>
  );
}
