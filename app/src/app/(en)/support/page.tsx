import type {Metadata} from 'next';
import {rich} from '@/components/rich';
import {getSummary, getMeta} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {PageFrame, PageHead, NextSteps} from '@/components/frame/frame';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {REPO_URL} from '@/lib/paths';
import {SUPPORT_ON, SUPPORT_URL} from '@/lib/support';
import '@/components/hubs/pages.css';

// Why the site asks for money, what it pays for, who receives it, and the one button (src/lib/support.ts). Short and
// plain: no counters, no targets, no pressure. Without a payment page in the build it says contributions open soon.
const t = pageT;
const description = () => describe(t('support.lead'), [t('support.who_body')]);
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  // "coming soon" is not worth a search result: in search engines and the sitemap once there is a payment page
  return pageMeta({titles: [t('support.seo_title'), t('support.title')], description: description(), path: '/support/', noindex: !SUPPORT_ON});
}
/** a list of sentences: the language's own, else English */
const items = (key: string): string[] => {
  const v = t.raw(key);
  return Array.isArray(v) ? (v as string[]) : [];
};

export default async function Support({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const s = getSummary();
  const meta = getMeta();
  return (
    <PageFrame here={here('/support/')} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/support/', name: t('support.title'), description: description()})}>
      <PageHead t={t} crumbs={[]} here={t('support.title')} title={t('support.title')} answer={[]} />
      <div className="f-prose" data-slot="support">
        <p className="f-lead">{t('support.lead')}</p>

        <h2 id="pays">{t('support.pays_title')}</h2>
        <ul>
          {items('support.pays_items').map((x, i) => (
            <li key={i}>{x}</li>
          ))}
        </ul>

        <h2 id="who">{t('support.who_title')}</h2>
        <p>{t('support.who_body')}</p>
        <p>{t('support.pay_body')}</p>
        {SUPPORT_ON ? (
          <>
            <p className="support-go">
              <a className="btn primary" href={SUPPORT_URL} target="_blank" rel="noopener noreferrer" data-slot="support-contribute">
                {t('support.button')}
              </a>
            </p>
            <p>{t('support.button_note')}</p>
          </>
        ) : (
          <p data-slot="support-soon">
            <b>{t('support.soon')}</b>
          </p>
        )}
        <p>{t('support.same')}</p>

        <h2 id="other">{t('support.other_title')}</h2>
        <p>
          {rich(t, 'support.other_body', {
            github: (
              <a href={REPO_URL} target="_blank" rel="noopener noreferrer">
                GitHub
              </a>
            ),
          })}
        </p>
      </div>
      <NextSteps t={t} items={[{href: '/about/', label: t('about.title')}, {href: '/privacy/', label: t('privacy.title')}, {href: '/', label: t('nav.home')}]} />
    </PageFrame>
  );
}
