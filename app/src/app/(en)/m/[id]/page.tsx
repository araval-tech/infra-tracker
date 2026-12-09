import type {Metadata} from 'next';
import Link from '@/components/link';
import {notFound} from 'next/navigation';
import {date, num, money, duration} from '@/i18n';
import {addDays} from '@/lib/format';
import {getMetroLine, getMetro, getPages, getMeta} from '@/lib/data';
import {pageMeta, pageLd, describe, sentence, facets, shortName} from '@/lib/seo';
import type {MetroLine} from '@/lib/model-extra';
import {metroStatusKey} from '@/components/ui';
import {SrcLinks, Quote, mSrc} from '@/components/evidence';
import {MetroMark} from '@/components/marks';
import {TransitMap} from '@/components/transit/transit-map';
import {AlongLine} from '@/components/transit/along-line';
import {Reveal} from '@/components/transit/reveal';
import {transitLegend} from '@/components/transit/legend';
import {metroLines, type TransitData} from '@/lib/transit';
import {Share} from '@/components/project/share';
import {TenderList} from '@/components/tenders/tender-list';
import {TendersNear} from '@/components/tenders/tenders-near';
import {metroHref, metroCityHref} from '@/lib/paths';
import {Info} from '@/components/icons';
import {metroOverlay} from '@/components/metro/metro-map';
import {AwardList} from '@/components/metro/awards';
import {PackageList} from '@/components/metro/packages';
import {FollowRow} from '@/components/follow/feed-link';
import {TellUs} from '@/components/tellus/tell-us';
import {WhereItStands} from '@/components/rail/where-it-stands';
import {PageFrame, PageHead, KeyFacts, Section, More, Fold, Actions, FrameMap, About, NextSteps, type KeyFact, Summary} from '@/components/frame/frame';
import {metroSummary} from '@/lib/summary';
import {History, type HistoryItem} from '@/components/frame/history';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {agencyOf, agencyHref} from '@/lib/firms';
import {newsFor} from '@/lib/news';
import {InTheNews} from '@/components/news/in-the-news';

const corpAgency = (corp: string | null | undefined) => agencyOf(['metro'], corp);

export const dynamicParams = false;
const t = pageT;

export function generateStaticParams() {
  return getPages().m.map((id) => ({id}));
}

// how late ("Late by 11 months (333 days)"): its own sentence in the data, never cut out of the late text
const statusLine = (l: MetroLine) => (l.status.late && l.status.late_days ? t.msg(l.status.late_by) : t.msg(l.status.long));
const shareLine = (l: MetroLine) => t('metro.share_text', {name: t.named(l.name), status: t.msg(l.status.long), extra: l.status.late && l.status.late_by ? t.msg(l.status.late_by) + t('list.stop') : ''}).trim();

/** Title and description from the page's own facts. "Namma Metro Purple Line status: Challaghatta – Whitefield". */
function seo(id: string) {
  const l = getMetroLine(id);
  const f = l.facts;
  // in another language the translated name, whole (contract 2.36)
  const ln = t.named(l.name);
  const colon = ln === l.name ? l.name.indexOf(': ') : -1;
  const what = facets(['status', l.sections.length ? 'opening_dates' : f.target ? 'target' : null, l.cost?.cost_cr ? 'cost' : null]);
  // "Namma Metro Purple Line": usable alone only when no other line's name starts the same way
  const head = colon > 0 ? l.name.slice(0, colon) : '';
  const headAlone = !!head && (getMetro()?.lines ?? []).filter((x) => x.name.startsWith(head + ': ') || x.name === head).length === 1;
  const titles =
    colon > 0
      ? [t('seo.m_status', {line: head, route: l.name.slice(colon + 2)}), headAlone && !head.includes(l.city) ? `${head}, ${l.city}: ${what}` : null, headAlone ? `${head}: ${what}` : null, shortName(l.name)]
      : [l.name.includes(l.city) ? null : `${ln}, ${t.place(l.city)}: ${what}`, `${ln}: ${what}`, `${ln}: ${t('seo.facet.status')}`, ln === l.name ? shortName(l.name) : ln];
  const late = l.status.late && l.status.late_by ? t.msg(l.status.late_by) : null;
  const description = describe(`${ln}${l.name.includes(l.city) ? '' : ` (${t.place(l.city)})`}: ${sentence([t('metro.status.' + l.status.key), late].filter(Boolean).join(t('list.comma')))}`, [
    f.open_km !== null && f.length_km ? sentence(t('metro.open_km', {open: num(f.open_km, f.open_km % 1 ? 1 : 0), total: num(f.length_km, f.length_km % 1 ? 1 : 0)})) : f.length_km ? sentence(t('frame.list.km', {km: num(f.length_km, f.length_km % 1 ? 1 : 0)})) : null,
    f.stations ? sentence(t('metro.stations_n', {n: f.stations})) : null,
    f.target && !late ? sentence(t('seo.target', {date: date(t, f.target)})) : null,
    t('seo.tail'),
  ]);
  return {l, titles, description};
}

export async function generateMetadata({params}: {params: Promise<{id: string; lang?: string}>}): Promise<Metadata> {
  const {id, lang} = await params;
  pageLocale(lang);
  const {titles, description} = seo(id);
  return pageMeta({titles, description, path: metroHref(id), image: `og/${id}.png`, type: 'article'});
}

export default async function MetroPage({params}: {params: Promise<{id: string; lang?: string}>}) {
  const {id, lang} = await params;
  pageLocale(lang);
  if (!getPages().m.includes(id)) notFound();
  const l = getMetroLine(id);
  const meta = getMeta();
  const S = (s: Parameters<typeof mSrc>[1]) => mSrc(t, s);
  const f = l.facts;
  const openKm = f.open_km !== null && f.length_km ? t('metro.open_km', {open: num(f.open_km, f.open_km % 1 ? 1 : 0), total: num(f.length_km, f.length_km % 1 ? 1 : 0)}) : null;
  const late = l.status.late && !!l.status.late_text;
  const sk = metroStatusKey(l.status.key, l.status.late);
  // each fact once: target moves are listed under "Is it late?", progress is the bar under "Status now"
  const when = l.when.filter((w) => !(l.targets.length > 1 && w.msg.key === 'metro.when.target_moved') && !(f.progress_pct !== null && (w.msg.key === 'metro.when.progress' || w.msg.key === 'metro.when.progress_part')));
  // 97.25 stays 97.25 (a source's own precision), 60 stays 60
  const pctText = f.progress_pct !== null ? String(Number(f.progress_pct.toFixed(2))) : '';
  const progressSrc = l.when.find((w) => w.msg.key === 'metro.when.progress' || w.msg.key === 'metro.when.progress_part')?.src ?? null;
  // contracts on this line; the ones for its whole project / network are counted here and listed on the city page
  const awards = l.awards ?? [];
  // the line's contract packages; an award that is one of them is listed there only (prepare-views.mjs)
  const packages = l.packages ?? [];
  const wider = (l.awards_wider?.project ?? 0) + (l.awards_wider?.system ?? 0);
  const kmOf = (n: number) => t('frame.list.km', {km: num(n, n % 1 ? 1 : 0)});
  // 2. key facts
  const facts: KeyFact[] = [
    {key: 'status', label: t('frame.fact.status'), value: t('metro.status.' + l.status.key), note: l.status.src?.date ? t('frame.note.as_of', {date: date(t, l.status.src.date.slice(0, 10))}) : null, sources: S(l.status.src)},
    f.target
      ? {key: 'date', label: t(late || f.target < l.as_of ? 'frame.fact.was_due' : 'frame.fact.due'), value: date(t, f.target), note: [late ? statusLine(l) : null, f.target_project ? t('metro.target_scope_project', {project: f.target_project}) : null].filter(Boolean).join('. ') || null, tone: late ? 'late' : undefined, sources: S(l.targets[l.targets.length - 1]?.src ?? null)}
      : {key: 'date', label: t('frame.fact.finish'), value: null, note: t('frame.note.no_date')},
    {key: 'cost', label: t('frame.fact.cost'), value: l.cost?.cost_cr ? money(t, l.cost.cost_cr * 1e7, true) : null, note: [l.cost?.scope === 'project' ? (l.cost.project_name ? t('metro.cost_scope_named', {project: l.cost.project_name}) : t('metro.cost_scope_project')) : l.cost?.scope === 'part' && l.cost.project_name ? t('metro.cost_scope_part', {project: l.cost.project_name}) : null, l.cost?.revision ? t('metro.cost_latest', {first: money(t, l.cost.revision.cost_cr * 1e7, true)}) : null].filter(Boolean).join('. ') || null, sources: S(l.cost?.src ?? null)},
    f.progress_pct !== null
      ? {key: 'work', label: t('frame.fact.work'), value: pctText + '%', bar: {pct: f.progress_pct, s: sk}, note: f.progress_part ? t('metro.work_part', {part: f.progress_part, date: f.progress_as_of ? date(t, f.progress_as_of) : '—'}) : f.progress_as_of ? t('frame.note.as_of', {date: date(t, f.progress_as_of)}) : null, sources: S(progressSrc)}
      : {key: 'length', label: t('frame.list.col.length'), value: f.length_km ? kmOf(f.length_km) : null, note: f.stations ? t('metro.stations_n', {n: f.stations}) : null},
  ];
  // 4. dated lists
  const sections: HistoryItem[] = l.sections.map((x) => ({
    date: x.date ?? '',
    when: x.fy ? 'FY ' + x.fy : null,
    kind: 'actual',
    text: ([x.from, x.to].filter(Boolean).join(' – ') || t('metro.section_unnamed')) + (x.km ? ` (${num(x.km, x.km % 1 ? 1 : 0)} km)` : ''),
    sources: S(x.src),
  }));
  const targets: HistoryItem[] = l.targets.map((x) => ({
    date: x.date,
    kind: 'planned',
    text: (
      <>
        {t('frame.metro.target')}
        {x.stated_on ? ', ' + t('project.as_of', {date: date(t, x.stated_on)}) : ''}
        {x.moved ? <span className="is-late">{t('list.dot')}{t('metro.moved_later', {duration: duration(t, addDays(x.date.length === 7 ? x.date + '-01' : x.date, -x.moved), x.date.length === 7 ? x.date + '-01' : x.date, 'long')})}</span> : null}
      </>
    ),
    note: x.repeated ? t('metro.repeated', {n: x.repeated}) : null,
    sources: S(x.src),
  }));
  const events: HistoryItem[] = l.events.length > 1 ? l.events.map((e) => ({date: e.date?.slice(0, 10) ?? '', kind: e.date_kind === 'planned' ? 'planned' : 'actual', text: t.msg(e.title), sources: e.url ? [{label: t.has('src.' + e.kind) ? t('src.' + e.kind) : e.kind, url: e.url}] : []})) : [];
  const hasAwards = !!(awards.length || wider);
  const awardAnchor = packages.some((p) => p.status === 'awarded') ? 's-packages' : hasAwards ? 's-awards' : undefined;
  // the sections opened are in "Along the line" (with the open km), so the dated lists below keep targets, contracts
  // and the history
  const dated = targets.length + events.length > 0 || hasAwards || packages.length > 0;
  // the map: this line in its own colour (a fast train: the railway symbol), open stretches solid with illustrative
  // trains, the rest dashed or dotted (lib/transit.ts); a fast train rides its line once
  const fast = (l as MetroLine & {cat?: string}).cat === 'fast';
  const fx: TransitData = {fam: fast ? 'fast' : 'metro', lines: metroLines(l, [t.official(l.name) ? t.named(l.name) : l.short, t('metro.status.' + l.status.key)].join(t('list.dot')), 0, fast ? 'fast' : 'metro'), points: metroOverlay([l], t).points ?? null};
  // a drawn corridor (backend corridor_lines.py): what is the agency's own route and what is our estimate
  const cor = l.route.status === 'corridor' ? l.route.corridor : null;
  const mappedLine = !!cor?.stations?.length; // mapped station by station (backend corridor_mapped.py)
  const corridorNote = cor
    ? [cor.official.length ? 'drawn' : null, cor.estimate.length ? 'estimate' : null, cor.osm?.length ? (mappedLine ? 'works' : 'osm') : null, mappedLine ? (cor.stations?.some((s) => s.conf === 'official') ? 'stations_drawn' : 'stations') : null, 'credit']
        .filter(Boolean)
        .map((k) => t('metro.corridor_note.' + k, {agency: cor.agency ?? l.system}))
        .join(' ')
    : null;
  const hasSteps = !!l.milestones?.steps?.length;
  const about = (
    <About
      id="s-facts"
      title={t('frame.about')}
      rows={[
        {
          key: 'what',
          label: t('metro.s.what'),
          body: (
            <>
              <p>
                {l.what[0] ? t.msg(l.what[0]) : t('story.none')} <SrcLinks sources={S(l.what_src)} t={t} />
              </p>
              {l.what.slice(1).map((w, i) => (
                <p key={i} className="f-about-sub">
                  {t.msg(w)}
                </p>
              ))}
              {f.termini.length === 2 ? <p className="f-about-sub">{f.termini.join(' – ')}</p> : null}
              {l.parent ? <p className="f-about-sub">{l.parent.page ? <Link prefetch={false} href={metroHref(l.parent.id)}>{t('metro.parent', {name: t.named(l.parent.name)})}</Link> : t('metro.parent', {name: t.named(l.parent.name)})}</p> : null}
              {l.children.length ? (
                <p className="f-about-sub">
                  {t('metro.children')}:{' '}
                  {l.children.map((c, i) => (
                    <span key={c.id}>
                      {i ? ', ' : ''}
                      {c.page ? <Link prefetch={false} href={metroHref(c.id)}>{t.named(c.name)}</Link> : t.named(c.name)}
                    </span>
                  ))}
                </p>
              ) : null}
            </>
          ),
        },
        {
          key: 'where',
          label: t('metro.s.where'),
          body: (
            <>
              <p>{l.where ? t.msg(l.where) : t.place(l.city)}</p>
              {l.city_page ? (
                <p className="f-about-sub">
                  <Link prefetch={false} href={metroCityHref(l.city_slug)}>
                    {t('metro.city_title', {city: l.city})}
                  </Link>
                </p>
              ) : null}
            </>
          ),
        },
        // status, km running and work done are in the tiles and the milestones when the line has them
        hasSteps ? null : {
          key: 'status',
          label: t('metro.s.status'),
          body: (
            <>
              <p>
                {t.msg(l.status.long)} <SrcLinks sources={S(l.status.src)} t={t} />
              </p>
              {openKm ? <p className="f-about-sub">{openKm}</p> : null}
              {f.progress_pct !== null ? <p className="f-about-sub">{f.progress_part ? t('metro.progress_part', {pct: pctText, part: f.progress_part, date: f.progress_as_of ? date(t, f.progress_as_of) : '—'}) : t('metro.progress', {pct: pctText, date: f.progress_as_of ? date(t, f.progress_as_of) : '—'})}</p> : null}
              <Quote text={l.status.src?.quote} t={t} />
            </>
          ),
        },
        // openings and target dates have their own dated lists below; this row only when they are missing
        sections.length || targets.length ? null : {
          key: 'when',
          label: t('metro.s.when'),
          body: when.length ? (
            when.map((w, i) => (
              <p key={i} className={i ? 'f-about-sub' : undefined}>
                {t.msg(w.msg)} <SrcLinks sources={S(w.src)} t={t} />
              </p>
            ))
          ) : (
            <p>{t('story.none')}</p>
          ),
        },
        {
          key: 'late',
          label: t('metro.s.late'),
          body: (
            <>
              <p className={late ? 'is-late' : undefined}>{l.status.late_text ? t.msg(l.status.late_text) : t('rail.late_none')}</p>
              {l.status.caveat ? <p className="f-about-sub">{l.status.caveat.key === 'metro.late.caveat' ? t('metro.late_caveat_full') : l.status.caveat.text.charAt(0).toUpperCase() + l.status.caveat.text.slice(1) + '.'}</p> : null}
            </>
          ),
        },
        {
          key: 'who',
          label: t('metro.s.who'),
          body: (
            <>
              <p>{l.who ? t.msg(l.who) : t('story.none')}</p>
              {l.who_lines.slice(1).map((w, i) => (
                <p key={i} className="f-about-sub">
                  {t.msg(w.msg)} <SrcLinks sources={S(w.src)} t={t} />
                </p>
              ))}
            </>
          ),
        },
      ]}
    />
  );
  const notes: string[] = [...(l.dq?.flags.length ? [t.msg(l.dq.flags[0])] : []), t('metro.osm_credit'), ...(l.stations.length ? [t('metro.stations_osm')] : [])];
  return (
    <PageFrame here={here(metroHref(id))}
      t={t}
      asOf={l.as_of}
      fixture={meta.data_mode === 'fixture'}
      ld={pageLd({
        path: metroHref(id),
        name: t.named(l.name),
        description: seo(id).description,
        crumbs: [{name: t('nav.metro'), path: '/metro/'}, {name: t.place(l.city), path: l.city_page !== false ? metroCityHref(l.city_slug) : null}],
        about: {name: l.name, region: l.state},
      })}
    >
      <PageHead
        t={t}
        crumbs={[{slug: '', name: t('nav.metro'), href: '/metro/'}, {slug: l.city_slug, name: l.city, href: metroCityHref(l.city_slug), page: l.city_page}]}
        mark={<MetroMark colour={l.colour} label={l.system} />}
        title={t.named(l.name)}
        official={t.official(l.name)}
        sub={t('metro.eyebrow', {system: l.system, city: l.city})}
        /* the tiles carry status, date and cost (with their sources): no answer line repeating them */
        answer={[]}
      />
      <KeyFacts facts={facts} t={t} />
      <Summary t={t} lines={metroSummary(l, t)} />
      <AlongLine l={l} t={t} fast={fast} />
      <div className="f-split f-split-map">
        <FrameMap label={t('frame.map_title')} tall>
          <TransitMap
            data={fx}
            bbox={l.bbox}
            name={l.name}
            legend={transitLegend(fx, t)}
            stations
            run={fast}
            caption={corridorNote}
            footRoom={corridorNote ? (cor?.packages?.length ? 110 : 64) : 0}
            context={cor?.context ?? null}
            packages={cor?.packages?.length ? cor.packages : undefined}
            colour={l.colour}
            cards={{[l.id]: {title: t.official(l.name) ? t.named(l.name) : l.short, sub: [f.length_km ? t('frame.list.km', {km: num(f.length_km, f.length_km % 1 ? 1 : 0)}) : null, f.stations ? t('metro.stations_n', {n: f.stations}) : null].filter(Boolean).join(' · ') || null, chip: {kind: 'metro', status: l.status.key, late: l.status.late}, fact: openKm, cost: null, href: null, self: true}}}
          />
          {l.route.status === 'none' ? <p className="map-banner">{t('metro.no_route')}</p> : null}
        </FrameMap>
        {hasSteps ? (
          <Reveal className="w2t-road">
            <WhereItStands ms={l.milestones} t={t} anchors={{tenders: 's-tenders', awarded: awardAnchor}} />
          </Reveal>
        ) : (
          about
        )}
      </div>
      {dated ? (
        <div className="f-split">
          <div className="f-stack">
            {targets.length ? (
              <Section id="s-targets" title={t('metro.s.targets')}>
                <History items={targets} t={t} plain />
              </Section>
            ) : null}
            {packages.length ? (
              <Section id="s-packages" title={t('metro.packages.title')}>
                <Reveal className="w2t-awards">
                  <PackageList rows={packages} t={t} />
                </Reveal>
              </Section>
            ) : null}
            {hasAwards ? (
              <Section id="s-awards" title={t(packages.some((p) => p.status === 'awarded') ? 'metro.packages.others' : 'metro.s.awards')}>
                <Reveal className="w2t-awards">
                  <AwardList rows={awards} t={t} />
                </Reveal>
                {wider ? (
                  <p className="f-small">
                    {t('metro.awards_wider', {n: num(wider)})}{' '}
                    {l.city_page ? (
                      <Link prefetch={false} href={metroCityHref(l.city_slug) + '#s-awards'}>
                        {t('metro.city_title', {city: l.city})}
                      </Link>
                    ) : (
                      t('metro.city_title', {city: l.city})
                    )}
                  </p>
                ) : null}
              </Section>
            ) : null}
            {events.length ? (
              <Section id="s-ev" title={t('metro.s.events')}>
                <History items={events} t={t} />
              </Section>
            ) : null}
          </div>
          {hasSteps ? <aside className="f-aside">{about}</aside> : null}
        </div>
      ) : hasSteps ? (
        <div className="f-split">{about}</div>
      ) : null}
      <More t={t}>
        {l.stations.length ? (
          <Fold id="s-stations" title={t('metro.s.stations')} meta={num(l.stations.length)}>
            <ol className="stations">
              {l.stations.map((x, i) => (
                <li key={i} data-open={x.status === 'open' ? 'true' : 'false'}>
                  <i style={{borderColor: l.colour ?? 'var(--metro-neutral)'}} aria-hidden="true" />
                  {x.name}
                  {x.status !== 'open' ? <span className="rep">{t('list.dot')}{t('metro.station_construction')}</span> : null}
                </li>
              ))}
            </ol>
          </Fold>
        ) : null}
        <Fold id="s-cost" title={t('metro.s.cost')}>
          {l.cost ? (
            <>
              <p className="f-lead">
                {t.msg(l.cost.msg)} <SrcLinks sources={S(l.cost.src)} t={t} />
              </p>
              {l.cost.revision ? (
                <p className="sub">
                  {t.msg(l.cost.revision.msg)} <SrcLinks sources={S(l.cost.revision.src)} t={t} />
                </p>
              ) : null}
              {l.cost.lineage.length > 1 ? (
                <ol className="cl-rows plain">
                  {l.cost.lineage.map((x, i) => (
                    <li key={i}>
                      <div className="ct-top">
                        <span>
                          <span className="ct-kind">{t.has('costlog.kind.' + x.kind) ? t('costlog.kind.' + x.kind) : x.kind}</span>
                          {x.as_of ? <span className="ct-when">{t('list.dot')}{date(t, x.as_of)}</span> : null}
                        </span>
                        <span className="ct-amt">{money(t, x.cost_cr * 1e7, true)}</span>
                      </div>
                      <p className="ct-basis">
                        {x.basis ? t.msg(x.basis) : ''} <SrcLinks sources={S(x.src)} t={t} />
                        {x.repeated ? t('list.dot') + t('metro.repeated', {n: x.repeated}) : ''}
                      </p>
                    </li>
                  ))}
                </ol>
              ) : null}
              <Quote text={l.cost.src?.quote} t={t} />
            </>
          ) : (
            <p className="gap">{t('story.none')}</p>
          )}
        </Fold>
        <Fold id="s-tenders" title={t('metro.s.tenders')} meta={l.tenders.length ? String(l.tenders.length) : null}>
          <TenderList rows={l.tenders} asOf={l.as_of} emptyText={t('metro.tenders_none')} limit={5} />
        </Fold>
        <Fold title={t('metro.tenders_near', {place: l.state})}>
          <TendersNear inFold state={l.state} asOf={l.as_of} exclude={l.tenders.map((x) => x.id)} sector="metro" title="metro.tenders_near" />
        </Fold>
        {l.unverified.length ? (
          <Fold id="s-unv" title={t('metro.s.unverified')} meta={num(l.unverified.length)}>
            <ul className="flags">
              {l.unverified.map((u, i) => (
                <li key={i}>
                  <Info />
                  <p>
                    {u.note ? t('list.paren', {text: `${u.field}: ${u.value}`, note: t.msg(u.note)}) : `${u.field}: ${u.value}`} {u.url ? <SrcLinks sources={[{label: u.kind && t.has('src.' + u.kind) ? t('src.' + u.kind) : u.kind ?? '', url: u.url}]} t={t} /> : null}
                  </p>
                </li>
              ))}
            </ul>
          </Fold>
        ) : null}
        <Fold title={t('frame.more.notes')} meta={String(notes.length)}>
          <ul className="f-notes">
            {notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </Fold>
        <Fold id="s-sources" title={t('metro.s.sources')} meta={num(l.sources.length)}>
          <ul className="src-list">
            {l.sources.map((x, i) => (
              <li key={i}>
                <a href={x.url} target="_blank" rel="noopener noreferrer">
                  {x.title || x.url}
                </a>
                <span className="rep">
                  {' '}
                  · {t.has('src.' + x.kind) ? t('src.' + x.kind) : x.kind}
                  {x.date ? t('list.dot') + date(t, x.date) : ''}
                </span>
              </li>
            ))}
          </ul>
        </Fold>
        {/* opened from the footer\'s "Report a mistake" */}
        <TellUs pageId={id} name={l.name} dataDate={l.as_of} tucked />
      </More>
      <Actions t={t}>
        <FollowRow t={t} follow={{id, kind: 'metro', title: l.name, href: metroHref(id), asOf: l.as_of}} />
        <Share text={shareLine(l)} path={`m/${id}/`} ogPath={`og/${id}.png`} />
      </Actions>
      <InTheNews rows={newsFor(id)} />
      <NextSteps t={t} items={[l.city_slug && getPages().mc.includes(l.city_slug) ? {href: metroCityHref(l.city_slug), label: t('frame.next_metro_city', {city: l.city})} : null, {href: '/metro/', label: t('frame.next_metro')}, corpAgency(l.corp) ? {href: agencyHref(corpAgency(l.corp)!.slug), label: t('firms.next_agency', {agency: corpAgency(l.corp)!.label})} : {href: '/', label: t('roads.next_map')}]} />
    </PageFrame>
  );
}
