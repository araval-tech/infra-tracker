import type {Metadata} from 'next';
import {date, num} from '@/i18n';
import {getChanges, getSummary, getMeta, getBrowse, getRoads} from '@/lib/data';
import {pageMeta, pageLd, fixedDesc} from '@/lib/seo';
import {PageFrame, PageHead, NextSteps, More, Fold, type AnswerPart} from '@/components/frame/frame';
import {ChangeList} from '@/components/changes/change-list';
import {Receipts} from '@/components/hubs/receipts';
import {HubMotion} from '@/components/hubs/hub-motion';
import {getReceipts} from '@/lib/hubs-data';
import '@/components/hubs/hubs.css';
import {asset} from '@/lib/paths';
import {rich} from '@/components/rich';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';

const t = pageT;
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: [t('seo.changes_title'), t('changes.title')], description: fixedDesc(t('seo.changes_description')), path: '/changes/'});
}

export default async function Changes({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const c = getChanges();
  const s = getSummary();
  const meta = getMeta();
  const days = c.window_days ?? 120;
  const main = c.rows.filter((r) => r.type !== 'tender').length;
  // state names for the slugs the change feed carries
  const b = getBrowse();
  const nameOf = new Map<string, string>([...b.states.map((x) => [x.slug, x.name] as [string, string]), ...b.rail.states.filter((x) => x.name).map((x) => [x.slug, x.name!] as [string, string]), ...getRoads().states.filter((x) => x.name).map((x) => [x.slug, x.name!] as [string, string])]);
  const title = (slug: string) => slug.split('-').map((w) => (w === 'and' ? w : w.charAt(0).toUpperCase() + w.slice(1))).join(' ');
  const states = [...new Set(c.rows.flatMap((r) => r.st ?? []))].map((slug) => ({slug, name: nameOf.get(slug) ?? title(slug)})).sort((a, x) => a.name.localeCompare(x.name));
  const answer: AnswerPart[] = c.rows.length ? [{text: t('changes.answer_total', {n: c.rows.length, days: num(days)})}, ...(main ? [{text: t('changes.answer_main', {n: main})}] : []), ...(c.rows.length - main ? [{text: t('changes.answer_tenders', {n: c.rows.length - main})}] : [])] : [];
  return (
    <PageFrame here={here('/changes/')} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/changes/', name: t('changes.title'), description: fixedDesc(t('seo.changes_description'))})}>
      <PageHead t={t} crumbs={[]} here={t('nav.changes')} title={t('changes.h1')} answer={answer} />
      <div className="chg-page">
        <p className="f-lead">{t('changes.intro', {days: num(days)})}</p>
        <p className="f-small f-sec-lede">
          {t('changes.as_of', {date: date(t, c.as_of)})} {c.total > c.rows.length ? t('changes.capped', {n: num(c.rows.length), total: num(c.total)}) + t('summary.join') : ''}
          {rich(t, 'changes.feed_line', {link: <a href={asset('data/feeds/all.xml')}>{t('changes.feed_link')}</a>})}
        </p>
        {c.rows.length ? <Receipts rows={c.rows} receipts={getReceipts()} states={states} /> : <p className="f-list-msg">{t('changes.none')}</p>}
        <HubMotion />
      </div>
      {/* contract 2.18: what a news outlet reports and no official source has confirmed. Apart, folded, and only here. */}
      {c.reported?.length ? (
        <More t={t}>
          <Fold id="reported" title={t('changes.reported_title')} meta={num(c.reported.length)}>
            <p className="f-small" data-slot="reported-note">
              {t('changes.reported_lede')}
            </p>
            <ChangeList rows={c.reported} t={t} className="chg-reported" />
          </Fold>
        </More>
      ) : null}
      <NextSteps t={t} items={[{href: '/', label: t('roads.next_map')}, {href: '/tenders/', label: t('changes.next_tenders')}, {href: '/highways/', label: t('browse.footer_link')}]} />
    </PageFrame>
  );
}
