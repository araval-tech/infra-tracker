// /news/: Kaam Chalu Hai's articles about highway, metro and rail projects, newest first. Only articles the owner
// approved (`tracker news approve`) are here; with none yet, an empty state (noindex). English only for now.
import type {Metadata} from 'next';
import Link from '@/components/link';
import {getSummary, getMeta} from '@/lib/data';
import {getNews} from '@/lib/news';
import {pageMeta, pageLd} from '@/lib/seo';
import {PageFrame, PageHead, NextSteps} from '@/components/frame/frame';
import {NewsList} from '@/components/news/news-list';
import {asset} from '@/lib/paths';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import '@/components/news/news.css';
import '@/components/hubs/hubs.css';

const t = pageT;
const DESC = "News about India's highway, metro and rail projects: tenders, contracts, delays and openings, from official records and our own analysis.";

export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: ['News: highways, metro and rail projects', 'News'], description: DESC, path: '/news/', noindex: getNews().count === 0});
}

export default async function News({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const n = getNews();
  const s = getSummary();
  const meta = getMeta();
  return (
    <PageFrame here={here('/news/')} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/news/', name: 'News', description: DESC, type: 'CollectionPage'})}>
      <PageHead t={t} crumbs={[]} here="News" title="News" answer={n.count ? [{text: `${n.count} article${n.count === 1 ? '' : 's'}`}] : []} />
      <p className="nw-intro">
        {DESC} <a href={asset('news/rss.xml')}>RSS feed</a>
      </p>
      {n.preview_drafts ? <p className="nw-draft">Local preview: these are drafts, not approved articles. This build is never published.</p> : null}
      {n.count ? (
        <NewsList rows={n.rows} />
      ) : (
        <div className="nw-empty" data-slot="news-empty">
          <strong>No news articles yet.</strong>
          Articles appear here once they have been checked and approved. Meanwhile, see what changed recently on the projects we follow, or the latest tenders.
          <p>
            <Link href="/changes/">Recent changes</Link> · <Link href="/tenders/">Tenders</Link>
          </p>
        </div>
      )}
      <NextSteps t={t} items={[{href: '/changes/', label: 'Recent changes'}, {href: '/', label: t('roads.next_map')}]} />
    </PageFrame>
  );
}
