import type {Metadata} from 'next';
import {pageMeta, pageLd, describe, sentence} from '@/lib/seo';
import Link from '@/components/link';
import {num, date, money} from '@/i18n';
import {getTenders, getMeta, hasPage, getPinkBook} from '@/lib/data';
import {ArrowRight} from '@/components/icons';
import {PageFrame, PageHead, AsOf, Section, More, Fold} from '@/components/frame/frame';
import {TenderSearch} from '@/components/tenders/tender-search';
import {tendersHref} from '@/lib/paths';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {HBars} from '@/components/firms/viz';
import {HubMotion} from '@/components/hubs/hub-motion';
import {WithOutage, mostlyUnread} from '@/components/tenders/outage-note';
import {AggCount} from '@/components/tenders/aggregator';
import '@/components/hubs/hubs.css';
import '@/components/hubs/tenders.css';

const t = pageT;
const TOP = 12; // states drawn as bars; the rest are links under the chart
const seo = () => {
  const s = getTenders();
  return {titles: [t('seo.tenders_title'), t('tenders.title')], description: s ? describe(t('seo.tenders_description', {live: num(s.totals.live)}), [sentence(t('tenders.extended_count', {n: num(s.totals.extended_live ?? s.totals.extended)}))]) : t('tenders.title')};
};
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({...seo(), path: '/tenders/'});
}

// The shared page frame: the answer and key numbers; the one searchable, filterable list (default: open, biggest
// first; "Pushed back most" is one of its sorts); states with open tenders; the portals checked and the notes, folded.
// Living map (wave 2): the answer's numbers tick up, each pushed-back row draws its deadline's slide, the states are
// a bar chart of their open tenders (every state still a plain link).
export default async function TendersIndex({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const s = getTenders();
  const meta = getMeta();
  const pb = getPinkBook();
  if (!s) return null;
  const named = s.states.filter((x) => x.name);
  const withLive = named.filter((x) => (x.live ?? 0) > 0).sort((a, b) => b.live - a.live);
  // the chips add up to the headline: the states' open counts plus those whose state is not known
  const unknown = s.states.filter((x) => !x.name).reduce((a, x) => a + (x.live ?? 0), 0);
  const rest = [...withLive.slice(TOP), ...named.filter((x) => !(x.live ?? 0) && hasPage('t', x.slug))];
  // the portals are down for most of the tenders (contract 2.29): the outage note and the day they were last read
  const out = mostlyUnread(s.outage) ? s.outage : null;
  // the live count is of the run date (contract 2.38, issue #65: a tender past its closing date is closed), so its "as
  // of" is the export's date; the outage note and the source line keep the day the portals were last read
  return (
    <PageFrame here={here('/tenders/')} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/tenders/', name: t('tenders.title'), description: seo().description, type: 'CollectionPage'})}>
      <PageHead t={t} crumbs={[]} here={t('nav.tenders')} title={t('tenders.title')} answer={[{text: out ? t('tenders.count_read', {n: s.totals.live, date: date(t, s.as_of)}) : t('tenders.count', {n: s.totals.live})}, {text: t('tenders.extended_count', {n: num(s.totals.extended_live ?? s.totals.extended)}), tone: (s.totals.extended_live ?? s.totals.extended) ? 'late' : undefined}]} />
      <HubMotion count="main .f-answer > span > span > span" />
      <WithOutage t={t} info={out}>
        <AsOf>
          {t('frame.source')}: <a href="#t-portals">{t('frame.tenders.source')}</a>
          {t('list.dot') + (out ? t('tenders.outage.last_read', {date: date(t, out.read)}) : t('frame.note.as_of', {date: date(t, s.as_of)}))}
        </AsOf>
      </WithOutage>
      {/* contract 2.45: how many of the live tenders came via FreeTender, and its licence */}
      {s.aggregators?.[0] && s.totals.via_aggregator_live ? <AggCount n={s.totals.via_aggregator_live} a={s.aggregators[0]} t={t} /> : null}
      <Section id="t-list" title={t('tenders.search.label')}>
        <TenderSearch
          asOf={s.as_of}
          states={named.map((x) => ({name: x.name, slug: x.slug}))}
          sectors={s.sectors.map((x) => x.key).filter((k) => k !== 'non_transport')}
          kinds={s.kinds.map((x) => x.key)}
          live={s.totals.live}
          initial={s.biggest ?? s.closing_soon ?? []}
        />
      </Section>
      <Section id="t-states" title={t('tenders.states_title')}>
        {/* the states with the most open tenders as bars; every other state with a page stays a plain link below */}
        <div className="tn-states-chart">
          <HBars
            id="c-tender-states"
            title={t('w2h.tn.states_chart')}
            rows={[
              ...withLive.slice(0, TOP).map((x) => ({key: x.slug, label: t.place(x.name), href: hasPage('t', x.slug) ? tendersHref(x.slug) : null, value: x.live ?? 0, text: num(x.live ?? 0)})),
              ...(unknown ? [{key: '_unknown', label: t('tenders.state_unknown'), value: unknown, text: num(unknown), tone: 'muted' as const, total: true}] : []),
            ]}
          />
        </div>
        {rest.length ? (
          <ul className="chips state-chips tn-states-more">
            {/* states with a page but nothing open right now stay linked (count 0), so their page is reachable */}
            {rest.map((x) => (
              <li key={x.slug}>
                {hasPage('t', x.slug) ? (
                  <Link prefetch={false} className="chip-btn" href={tendersHref(x.slug)}>
                    {t.place(x.name)} <span className="count">{num(x.live ?? 0)}</span>
                  </Link>
                ) : (
                  <span className="chip-btn">
                    {t.place(x.name)} <span className="count">{num(x.live)}</span>
                  </span>
                )}
              </li>
            ))}
          </ul>
        ) : null}
      </Section>
      {/* contract 2.46: the works the Railway Board sanctioned in its Pink Book, a page of their own */}
      {pb ? (
        <Section id="t-pinkbook" title={t('pinkbook.title')}>
          <p className="tn-pb">{t('pinkbook.teaser', {n: num(pb.totals.works), amount: money(t, pb.totals.sanctioned_cr * 1e7, true), year: pb.year})}</p>
          <p>
            <Link className="go-link" href="/tenders/pink-book/">
              {t('pinkbook.teaser_link')}
              <ArrowRight />
            </Link>
          </p>
        </Section>
      ) : null}
      <More t={t}>
        <Fold id="t-portals" title={t('tenders.portals_title')} meta={num(s.portals.length)}>
          <div className="tbl-wrap">
            <table className="tbl">
              <tbody>
                {s.portals.map((p) => (
                  <tr key={p.key}>
                    <td>
                      <a href={p.url} target="_blank" rel="noopener noreferrer">
                        {p.name}
                      </a>
                    </td>
                    <td>
                      {t.has('tenders.portal_status.' + p.status) ? t('tenders.portal_status.' + p.status) : p.status}
                      {/* when it was last really read, for every portal: a portal that refuses us stays "blocked" with its date */}
                      {p.last_read ? t('list.dot') + t('tenders.outage.last_read', {date: date(t, p.last_read)}) : null}
                    </td>
                    <td className="tnum">{num(p.tenders ?? 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Fold>
        <Fold title={t('frame.more.notes')}>
          <ul className="f-notes">
            <li>{t('tenders.intro')}</li>
            <li>{t('tenders.caveat', {days: s.closed_days})}</li>
          </ul>
        </Fold>
      </More>
    </PageFrame>
  );
}
