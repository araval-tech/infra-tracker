// "In the news" on a project or builder page: the approved Kaam Chalu Hai articles about this project, or that name
// this builder (English only for now).
import Link from '@/components/link';
import type {NewsRow} from '@/lib/news-types';
import './news.css';

const day = (iso: string | null) => {
  if (!iso) return '';
  const d = new Date(iso.length === 7 ? iso + '-01' : iso);
  return d.toLocaleDateString('en-IN', {day: iso.length === 7 ? undefined : 'numeric', month: 'long', year: 'numeric'});
};

export function InTheNews({rows}: {rows?: NewsRow[] | null}) {
  if (!rows?.length) return null;
  return (
    <section className="f-sec nw-related" aria-labelledby="in-the-news" data-slot="in-the-news">
      <h2 id="in-the-news">In the news</h2>
      <ul className="nw-rel-list">
        {rows.slice(0, 5).map((r) => (
          <li key={r.slug}>
            <Link prefetch={false} href={`/news/${r.slug}/`}>
              {r.headline}
            </Link>
            <span className="nw-meta">
              {r.type_label} · {day(r.published)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
