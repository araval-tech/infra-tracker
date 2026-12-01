import type {Metadata} from 'next';
import {getMeta, getSummary} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {GLOSSARY_KEYS, termId} from '@/lib/glossary';
import {PageFrame, PageHead, NextSteps} from '@/components/frame/frame';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import '@/components/hubs/pages.css';

// Every word the site explains, on one page, in A–Z order: each entry has its own anchor (/glossary/#term-epc), which
// the in-page word popovers and the footer link to.
const t = pageT;
const terms = () =>
  GLOSSARY_KEYS.filter((k) => t.has(`glossary.${k}.term`) && t.has(`glossary.${k}.body`))
    .map((k) => {
      // "late" is written small where it is used in a sentence; a list of words wants it as a heading
      // (`glossary.<k>.title`: English only, a language without case keeps its term)
      return {key: k, id: termId(k), term: t.first([`glossary.${k}.title`, `glossary.${k}.term`]), body: t(`glossary.${k}.body`)};
    })
    .sort((a, b) => a.term.replace(/^%\s*/, '').localeCompare(b.term.replace(/^%\s*/, ''), t.locale === 'en' ? 'en' : t.tag, {sensitivity: 'base'}));
const seo = () => ({titles: [t('glossary.seo_title'), t('glossary.page_title')], description: describe(t('glossary.seo_description', {n: terms().length}))});

export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({...seo(), path: '/glossary/'});
}

export default async function Glossary({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const list = terms();
  const meta = getMeta();
  const s = getSummary();
  return (
    <PageFrame here={here('/glossary/')} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/glossary/', name: t('glossary.page_title'), description: seo().description})}>
      <PageHead t={t} crumbs={[]} here={t('nav.glossary')} title={t('glossary.page_title')} answer={[]} />
      <p className="f-lead">{t('glossary.intro')}</p>
      <nav className="gl-jump" aria-label={t('glossary.jump')} id="words">
        <ul className="chips state-chips">
          {list.map((x) => (
            <li key={x.key}>
              <a className="chip-btn" href={'#' + x.id}>
                {x.term}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      <dl className="gl-list" data-slot="glossary">
        {list.map((x) => (
          <div key={x.key} id={x.id} tabIndex={-1}>
            <dt>
              <a href={'#' + x.id}>{x.term}</a>
            </dt>
            <dd>{x.body}</dd>
          </div>
        ))}
      </dl>
      <p className="f-small">
        <a href="#words">{t('glossary.back_top')}</a>
      </p>
      <NextSteps t={t} items={[{href: '/', label: t('roads.next_map')}, {href: '/about/', label: t('about.title')}, {href: '/about/#report', label: t('about.report_title')}]} />
    </PageFrame>
  );
}
