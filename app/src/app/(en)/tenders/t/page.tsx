import type {Metadata} from 'next';
import {getMeta, getTenders, getSummary} from '@/lib/data';
import {pageMeta, pageLd, fixedDesc} from '@/lib/seo';
import {PageFrame, PageHead, NextSteps} from '@/components/frame/frame';
import {TenderShare} from '@/components/tenders/tender-detail';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';

// One tender, shareable: /tenders/t/?id=<id> (the id of a row in the tender files). A single static page, out of
// search results: the browser reads the id and fetches data/tenders/d/<id>.json (contract 2.22), the same file the
// Details toggle of a tender row opens.
const t = pageT;
const description = () => fixedDesc(t('tenders.detail.share_desc'));
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: [t('tenders.detail.share_title')], description: description(), path: '/tenders/t/', noindex: true});
}

export default async function TenderPage({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const meta = getMeta();
  // the export's run date: a tender's status and "Bids closed" are of that day (contract 2.38, issue #65), also while the
  // portals are down (the detail's outage line gives the day they were last read)
  const ts = getTenders();
  const asOf = ts?.as_of ?? getSummary().as_of;
  return (
    <PageFrame here={here('/tenders/t/')} t={t} asOf={asOf} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/tenders/t/', name: t('tenders.detail.share_title'), description: description(), crumbs: [{name: t('nav.tenders'), path: '/tenders/'}]})}>
      <PageHead t={t} crumbs={[{slug: '', name: t('nav.tenders'), href: '/tenders/'}]} here={t('tenders.detail.share_title')} title={t('tenders.detail.share_title')} answer={[]} />
      <TenderShare asOf={asOf} />
      <NextSteps t={t} items={[{href: '/tenders/', label: t('frame.next_tenders')}]} />
    </PageFrame>
  );
}
