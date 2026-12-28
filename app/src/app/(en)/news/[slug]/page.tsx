// /news/<slug>/: one approved article (English only for now): headline, dek, dateline, pictures drawn from our own
// data, lede, key facts, sections, sources (official documents and our own pages only) and the project pages.
import type {Metadata} from 'next';
import {Fragment} from 'react';
import {notFound} from 'next/navigation';
import Link from '@/components/link';
import {getSummary, getMeta} from '@/lib/data';
import {getNews, getNewsArticle, SECTOR_WORD, type NewsArticle} from '@/lib/news';
import {linker} from '@/lib/news-links';
import {pageMeta} from '@/lib/seo';
import {PageFrame, PageHead, NextSteps} from '@/components/frame/frame';
import {asset, SITE_URL} from '@/lib/paths';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {NewsMapFigure} from '@/components/news/live-map';
import '@/components/news/news.css';

const t = pageT;
export const dynamicParams = false;

export function generateStaticParams() {
  const rows = getNews().rows;
  return rows.length ? rows.map((r) => ({slug: r.slug})) : [{slug: '_none'}];
}

const day = (iso: string | null) => {
  if (!iso) return '';
  const d = new Date(iso.length === 7 ? iso + '-01' : iso);
  return d.toLocaleDateString('en-IN', {day: iso.length === 7 ? undefined : 'numeric', month: 'long', year: 'numeric'});
};
const TIER: Record<string, string> = {official: 'Official', court: 'Court', filing: 'Company', tracker: 'Kaam Chalu Hai'};

function ld(a: NewsArticle) {
  const url = `${SITE_URL}/news/${a.slug}/`;
  return {
    '@context': 'https://schema.org',
    '@type': 'NewsArticle',
    headline: a.headline,
    description: a.dek,
    datePublished: a.published,
    dateModified: a.published,
    inLanguage: 'en-IN',
    image: [`${SITE_URL}/news/img/${a.id}.png`],
    mainEntityOfPage: url,
    url,
    author: {'@type': 'Organization', name: 'Kaam Chalu Hai', url: SITE_URL || 'https://kaamchaluhai.in'},
    publisher: {'@type': 'Organization', name: 'Kaam Chalu Hai', url: SITE_URL || 'https://kaamchaluhai.in'},
    isBasedOn: a.sources.map((s) => s.url),
  };
}

export async function generateMetadata({params}: {params: Promise<{slug: string; lang?: string}>}): Promise<Metadata> {
  const {slug, lang} = await params;
  pageLocale(lang);
  const a = getNewsArticle(slug);
  if (!a) return {};
  return pageMeta({titles: [a.headline], description: a.dek, path: `/news/${slug}/`, image: `news/img/${a.id}.png`, type: 'article', noindex: !!a.draft_preview});
}

export default async function Article({params}: {params: Promise<{slug: string; lang?: string}>}) {
  const {slug, lang} = await params;
  pageLocale(lang);
  const a = getNewsArticle(slug);
  if (!a) notFound();
  const s = getSummary();
  const meta = getMeta();
  const [hero, ...more] = a.pictures;
  const fig = (p: NewsArticle['pictures'][number]) =>
    // a traced map with a live map (news 2.4): the same picture first, the living map in its place once it can load
    p.live ? (
      <NewsMapFigure key={p.src} src={p.src} caption={p.caption} w={p.w} h={p.h} live={p.live} eager={p === hero} />
    ) : (
    <figure className="nw-fig" key={p.src}>
      {/* tap to open the picture full size (station names on a map are small at phone width) */}
      <a href={asset(p.src)} target="_blank" rel="noopener">
        <img src={asset(p.src)} alt={p.caption} width={p.w ?? 1200} height={p.h ?? 640} loading={p === hero ? 'eager' : 'lazy'} />
      </a>
      <figcaption>{p.caption}</figcaption>
    </figure>
    );
  const pages = a.projects.filter((p) => p.href);
  // the builders, packages, lines and corridors the text names that have a page of ours: the first mention links to it
  // (called in reading order below: lede, key facts, then each section's paragraphs, bullets and table cells)
  const split = linker(a.links);
  const L = (text: string) =>
    split(text).map((p, i) =>
      p.href ? (
        <Link key={i} href={p.href} className="nw-link">
          {p.text}
        </Link>
      ) : (
        <Fragment key={i}>{p.text}</Fragment>
      ),
    );
  const firms = (a.links ?? []).filter((l) => l.kind === 'builder');
  const signOff = a.sign_off?.text ? a.sign_off.text.split(/(the .+? page on Kaam Chalu Hai)/) : [];
  const signHref = a.sign_off?.href ?? pages[0]?.href ?? null;
  return (
    <PageFrame here={here(`/news/${slug}/`)} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={ld(a)}>
      <article className="nw-art">
        <PageHead t={t} crumbs={[{slug: 'news', name: 'News', href: '/news/'}]} title={a.headline} sub={a.dek} answer={[]} />
        <p className="nw-dateline">
          {SECTOR_WORD[a.sector] ?? a.sector} · {a.type_label} · {day(a.published)}
        </p>
        {a.draft_preview ? <p className="nw-draft">Local preview of a draft: not approved, never published.</p> : null}
        {hero ? fig(hero) : null}
        <div className="nw-body">
          <p className="nw-lede">{L(a.lede)}</p>
          {a.key_facts.length ? (
            <aside className="nw-facts" aria-labelledby="nw-facts">
              <h2 id="nw-facts">Key facts</h2>
              <dl>
                {a.key_facts.map((k) => (
                  <div key={k.label} style={{display: 'contents'}}>
                    <dt>{k.label}</dt>
                    <dd>{L(k.value)}</dd>
                  </div>
                ))}
              </dl>
            </aside>
          ) : null}
          {a.sections.map((sec, i) => (
            <section key={i} aria-labelledby={`s${i}`}>
              <h2 id={`s${i}`}>{sec.subhead}</h2>
              {sec.note ? <p className="nw-note">{sec.note}</p> : null}
              {sec.paragraphs.map((p, j) => (
                <p key={j}>{L(p)}</p>
              ))}
              {sec.bullets?.length ? (
                <ul>
                  {sec.bullets.map((b, j) => (
                    <li key={j}>{L(b)}</li>
                  ))}
                </ul>
              ) : null}
              {sec.table?.rows?.length ? (
                <div className="nw-table">
                  <table>
                    <thead>
                      <tr>
                        {sec.table.columns.map((c) => (
                          <th key={c}>{c}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {sec.table.rows.map((r, j) => (
                        <tr key={j}>
                          {r.map((c, k) => (
                            <td key={k} className={c.length > 18 && /[a-z]{3}/i.test(c) ? 'nw-wrap' : undefined}>{L(c)}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
              {i === 0 && more.length ? more.map(fig) : null}
            </section>
          ))}
          {!a.sections.length && more.length ? more.map(fig) : null}
          {signOff.length ? (
            <p className="nw-signoff">
              {signOff.map((part, i) =>
                /page on Kaam Chalu Hai$/.test(part) && signHref ? (
                  <Link key={i} href={signHref}>
                    {part}
                  </Link>
                ) : (
                  <span key={i}>{part}</span>
                ),
              )}
            </p>
          ) : null}
        </div>
        {a.sources.length ? (
          <div className="nw-sources">
            <h2>Sources</h2>
            <ol>
              {a.sources.map((src) => (
                <li key={src.url + src.name}>
                  <a href={src.url} target="_blank" rel="noopener noreferrer">
                    {src.name}
                  </a>
                  {src.date ? ' · ' + day(src.date) : ''}
                  <span className="nw-tier">{TIER[src.tier] ?? src.tier}</span>
                </li>
              ))}
            </ol>
          </div>
        ) : null}
        {pages.length || firms.length ? (
          <div className="nw-pages">
            <h2>On Kaam Chalu Hai</h2>
            <ul>
              {pages.map((p) => (
                <li key={p.id}>
                  <Link href={p.href!}>{p.name}</Link>
                </li>
              ))}
              {firms.map((f) => (
                <li key={f.href}>
                  <Link href={f.href}>{f.name}</Link> · builder
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </article>
      <NextSteps t={t} items={[{href: '/news/', label: 'More news'}, pages[0] ? {href: pages[0].href!, label: pages[0].name} : null]} />
    </PageFrame>
  );
}
