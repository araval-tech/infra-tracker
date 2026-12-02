import type {Metadata} from 'next';
import {date} from '@/i18n';
import {getSummary, getMeta} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {TellUs} from '@/components/tellus/tell-us';
import {rich} from '@/components/rich';
import {PageFrame, PageHead, NextSteps} from '@/components/frame/frame';
import {CountChips} from '@/components/browse/browse';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {REPO_URL} from '@/lib/paths';
import '@/components/hubs/pages.css';

const t = pageT;
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: [t('seo.about_title'), t('about.title')], description: describe(t('about.intro'), [t('seo.about_more')]), path: '/about/'});
}

const EMAIL = 'contact@araval.in';
const mail = (key: string) => <p>{rich(t, key, {email: <a href={'mailto:' + EMAIL}>{EMAIL}</a>})}</p>;

export default async function About({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const s = getSummary();
  const meta = getMeta();
  return (
    <PageFrame here={here('/about/')} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/about/', name: t('about.title'), description: t('about.intro'), type: 'AboutPage'})}>
      <PageHead t={t} crumbs={[]} here={t('site.about')} title={t('about.title')} answer={[]} />
      <div className="f-prose" data-slot="about">
        <p className="f-lead">{t('about.lead')}</p>
        <h2 id="who">{t('about.who_title')}</h2>
        <p>{t('about.who_body')}</p>
        {mail('about.contact')}
        <h2 id="report">{t('about.report_title')}</h2>
        {/* the form says what it asks for and that every report is checked */}
        <div className="about-tellus">
          <TellUs pageId="about" name={t('site.name')} dataDate={s.as_of} open />
        </div>
        {mail('about.report_mail')}
        <h2 id="contribute">{t('about.contribute_title')}</h2>
        <p>
          {rich(t, 'about.contribute_body', {
            guide: (
              <a href={REPO_URL + '/blob/master/CONTRIBUTING.md'} target="_blank" rel="noopener noreferrer">
                {t('about.contribute_guide')}
              </a>
            ),
            github: (
              <a href={REPO_URL} target="_blank" rel="noopener noreferrer">
                GitHub
              </a>
            ),
          })}
        </p>
        {meta.preview ? (
          <>
            <h2>{t('about.preview_title')}</h2>
            <p>{t('about.preview_body')}</p>
          </>
        ) : null}
        <h2 id="data">{t('about.data_title')}</h2>
        <ul>
          {s.sources.map((src) => (
            <li key={src.id}>
              {src.url ? (
                <a href={src.url} target="_blank" rel="noopener noreferrer">
                  {src.label}
                </a>
              ) : (
                src.label
              )}
              {src.as_of ? t('list.dot') + t('project.as_of', {date: date(t, src.as_of)}) : ''}
            </li>
          ))}
        </ul>
        <p>{t('about.metro_body')}</p>
        <p>{t('about.roads_body')}</p>
        <h2 id="late">{t('about.late_title')}</h2>
        <p>{t('about.late_body')}</p>
        <h2 id="cost">{t('about.cost_title')}</h2>
        <p>{t('about.cost_body')}</p>
        <h2 id="evidence">{t('about.evidence_title')}</h2>
        <p>{t('about.evidence_body')}</p>
        <h2 id="map">{t('about.map_title')}</h2>
        <p>{t('about.map_body')}</p>
        <p>{t('about.routes_body')}</p>
        <p>{t('about.places_body')}</p>
      </div>
      <NextSteps t={t} items={[{href: '/', label: t('roads.next_map')}, {href: '/changes/', label: t('changes.all')}, {href: '/glossary/', label: t('nav.glossary')}]} />
    </PageFrame>
  );
}
