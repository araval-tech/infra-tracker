// A rail project page's body (app/(en)/r/[id]/page.tsx renders it; on a build with other languages the in-page
// language choice renders it again in the browser, components/lang/long-tail.tsx). Reads no build files: all it
// needs is in the model.
import {date, num, money, movedBy} from '@/i18n';
import type {RailView} from '@/lib/model-extra';
import {RailChip} from '@/components/ui';
import {SrcLinks, Quote} from '@/components/evidence';
import {RailMark} from '@/components/marks';
import {TransitMap} from '@/components/transit/transit-map';
import {transitLegend} from '@/components/transit/legend';
import {Reveal} from '@/components/transit/reveal';
import {railData} from '@/lib/transit';
import {Share} from '@/components/project/share';
import {TenderList} from '@/components/tenders/tender-list';
import {TendersNear} from '@/components/tenders/tenders-near';
import {railHref} from '@/lib/paths';
import {FollowRow} from '@/components/follow/feed-link';
import {TellUs} from '@/components/tellus/tell-us';
import {WhereItStands} from '@/components/rail/where-it-stands';
import {PageFrame, PageHead, KeyFacts, Section, More, Fold, Actions, FrameMap, About, NextSteps, type KeyFact} from '@/components/frame/frame';
import {RoutePicture} from '@/components/project/route-picture';
import {stepsWith, type StepData} from '@/lib/next-steps-data';
import {History, type HistoryItem} from '@/components/frame/history';
import type {T} from '@/i18n';
import type {HereProps} from '@/components/chrome';
import type {NewsRow} from '@/lib/news-types';
import {InTheNews} from '@/components/news/in-the-news';
import {PinkBookBlock} from '@/components/rail/pink-book';


export type RailModel = {id: string; r: RailView; meta: {as_of: string; data_mode: string}; ld: unknown; next: [StepData[], StepData[]]; here: HereProps; /** approved news articles about this project (English only for now) */ news?: NewsRow[] | null};

export const crore = (t: T, cr: number) => money(t, cr * 1e7, true);
// announced / DPR stage: not approved, so no target and nothing to be late against
const NOT_APPROVED = new Set(['announced', 'survey', 'dpr']);
// how late, from the count of days ("Late by 1 year and 5 months"; the late text's own part is r.late.late_by, with
// the days in brackets): never cut out of the English sentence
export const lateShort = (r: RailView, t: T) => (r.late ? t('metro.late_by', {duration: movedBy(t, r.late.days)}) : null);
export const shareLine = (r: RailView, t: T) => t('rail.share_text', {name: t.named(r.name), status: t('rail.status.' + r.status.key), extra: r.late?.late_by ? t.msg(r.late.late_by) + t('list.stop') : r.cost.cost_cr ? crore(t, r.cost.cost_cr) + t('list.stop') : ''}).trim();


export default function RailBody({m, t}: {m: RailModel; t: T}) {
  const {r, meta, id} = m;
  const approx = r.geometry_info?.approximate !== false;
  // the map (lib/transit.ts): the line in its status style, filled only up to the officially reported open km; a fast
  // train is the railway symbol and rides its line once
  const fast = (r as RailView & {cat?: string}).cat === 'fast';
  const fx = railData(r, approx ? t('rail.approx_route') : r.name, fast);
  const statusSrc = r.status.url ? [{label: r.status.url.includes('pib.gov.in') ? t('src.pib') : r.status.url.includes('sansad') ? t('src.rail_sansad') : r.status.url.includes('mospi.gov.in') ? t('src.mospi_flash') : t('project.source'), url: r.status.url, date: r.status.as_of}] : [];
  const fill = fx.fill;
  const kmN = (n: number) => num(n, n % 1 ? 1 : 0);
  // what the fill shows, with its source: the reported open km (the share of the length, not where on the line)
  const fillText = !fill
    ? null
    : r.status.key === 'commissioned'
      ? t('w2t.fill.all')
      : fill.frac > 0 && fill.open !== null && fill.total
        ? t('w2t.fill.share', {open: kmN(fill.open), total: kmN(fill.total)})
        : r.status.key === 'under_construction' || r.status.key === 'partly_commissioned'
          ? t('w2t.fill.none')
          : null;
  const caption = fillText ? (
    <p>
      <b>{fillText}</b>
      {fill && fill.frac > 0 && fill.frac < 1 ? ' ' + t('w2t.fill.not_where') : ''}
      {r.status.as_of ? t('list.dot') + t('frame.note.as_of', {date: date(t, r.status.as_of)}) : ''} <SrcLinks sources={statusSrc} t={t} />
    </p>
  ) : null;
  const rev = r.cost.revision;
  const max = Math.max(...r.lineage.map((x) => x.cost_cr || 0), 1);
  const statusWord = t.has('rail.status_short.' + r.status.key) ? t('rail.status_short.' + r.status.key) : t.msg(r.status.label);
  const late = lateShort(r, t);
  const lateAnswer =
    r.status.key === 'commissioned' ? t('rail.late_done') : NOT_APPROVED.has(r.status.key) ? t('rail.late_not_approved') : r.facts.target ? t('rail.late_on_time', {target: date(t, r.facts.target)}) : t('rail.late_none');

  // 2. key facts
  const km = r.facts.length_km;
  const pb = r.pink_book ?? null;
  // the date tile, by rule: the official target when one is published; else the date an official source expects the
  // first trains (so the tile never says "Not known" beside a step that gives a date); a line that is already open
  // has no finish date to wait for, so it gets no "Finish date: Not known" tile; else "Not known".
  const exp = r.facts.expected ?? null;
  const dateFact: KeyFact | null = r.facts.target
    ? {key: 'date', label: t(r.late || r.facts.target < r.as_of ? 'frame.fact.was_due' : 'frame.fact.due'), value: date(t, r.facts.target), note: late, tone: r.late ? 'late' : undefined}
    : exp && r.status.key !== 'commissioned'
      ? {key: 'date', label: t('frame.fact.expected'), value: date(t, exp.date), note: t('frame.note.first_service'), sources: exp.url ? [{label: exp.label ?? t('project.source'), url: exp.url, date: exp.as_of, quote: exp.quote}] : []}
      : r.status.key === 'commissioned'
        ? null
        : {key: 'date', label: t('frame.fact.finish'), value: null, note: NOT_APPROVED.has(r.status.key) ? t('frame.note.not_approved') : t('frame.note.no_date')};
  const facts: KeyFact[] = [
    {key: 'status', label: t('frame.fact.status'), value: statusWord, note: r.status.as_of ? t('frame.note.as_of', {date: date(t, r.status.as_of)}) : null, sources: statusSrc},
    ...(dateFact ? [dateFact] : []),
    // no cost of its own from PIB or Parliament: the Pink Book's sanctioned cost, said so (contract 2.46)
    !r.cost.cost_cr && !r.cost.combined && pb?.sanctioned_cr
      ? {key: 'cost', label: t('frame.fact.cost'), value: crore(t, pb.sanctioned_cr), note: t('pinkbook.rail.tile_note', {year: pb.year}), sources: [{label: t('pinkbook.rail.tile_note', {year: pb.year}), url: pb.url + (pb.page ? '#page=' + pb.page : ''), date: pb.published ?? undefined}]}
      : {key: 'cost', label: t('frame.fact.cost'), value: r.cost.cost_cr ? crore(t, r.cost.cost_cr) : null, note: rev?.comparable && rev.pct > 0 ? t('rail.since_sanction', {pct: rev.pct.toFixed(1)}) : !r.cost.cost_cr && r.cost.combined ? t('rail.combined_short') : null},
    // the kind of line is under the title already
    {key: 'length', label: t('frame.list.col.length'), value: km ? t('frame.list.km', {km: num(km, km % 1 ? 1 : 0)}) : null},
  ];
  // 4. dated lists
  const events: HistoryItem[] = r.events.map((e) => ({date: e.date.slice(0, 10), kind: e.date_kind === 'planned' ? 'planned' : 'actual', text: t.msg(e.title), sources: e.url ? [{label: e.label, url: e.url}] : []}));
  const sections: HistoryItem[] = r.sections.map((x) => ({
    date: x.as_of ?? '',
    kind: 'reported',
    text: (
      <>
        {x.name}
        {x.km ? ` (${num(x.km, x.km % 1 ? 1 : 0)} km)` : ''}: {/* plain words; the source's own wording in the tooltip */}
        {x.status && t.has('rail.status_short.' + x.status) && (!x.raw || /^\s*(already completed and )?(commissioned|completed|under construction|sanctioned)\.?\s*$/i.test(x.raw)) ? (
          <span title={x.raw ? t('rail.source_wording', {raw: x.raw}) : undefined}>{t('rail.status_short.' + x.status)}</span>
        ) : (
          x.raw ?? x.status
        )}
      </>
    ),
    sources: x.url ? [{label: t('project.source'), url: x.url}] : [],
  }));
  const progress: HistoryItem[] = r.progress.map((x) => ({
    date: x.as_of ?? '',
    kind: 'reported',
    text: x.item.charAt(0).toUpperCase() + x.item.slice(1),
    figure: x.km !== null ? t('rail.km', {km: num(x.km)}) : null,
    sources: x.url ? [{label: x.url.includes('pib') ? t('src.pib') : t('src.rail_sansad'), url: x.url, quote: x.quote}] : [],
  }));
  const dated = events.length + sections.length + progress.length > 0;
  const statusText = t.msg(r.status.story ?? r.status.long);
  const bare = (x: string) => x.trim().replace(/[.।]$/, '');
  const statusInSteps = !!r.milestones?.steps?.some((x) => [x.note, x.figure_text].some((m) => m && bare(t.msg(m)) === bare(statusText)));
  // the tracker sits beside the map; without one the details do, and the dated lists get the full width
  const hasSteps = !!r.milestones?.steps?.length;
  const about = (
    <About
      id="s-facts"
      title={t('frame.about')}
      rows={[
        {
          key: 'what',
          label: t('rail.s.what'),
          body: (
            <>
              <p>{r.what ? t.msg(r.what) : t('story.none')}</p>
              {/* an exact route's credit is on the map itself; say only when the line is approximate or missing */}
              {r.geometry_info?.text && (!r.geometry || approx) ? <p className="f-about-sub">{r.geometry ? t('rail.approx_route') : t('rail.no_route')}</p> : null}
              {r.geometry_info?.stations?.length ? <p className="f-about-sub">{r.geometry_info.stations.join(' – ')}</p> : null}
            </>
          ),
        },
        !(r.where || r.states.length) ? null : {
          key: 'where',
          label: t('rail.s.where'),
          body: (
            <>
              <p>{r.where ? t.msg(r.where) : r.states.join(', ')}</p>
            </>
          ),
        },
        // the status in words, unless a milestone step already says exactly that
        statusInSteps ? null : {
          key: 'status',
          label: t('rail.s.status'),
          body: (
            <p>
              {t.msg(r.status.story ?? r.status.long)} <SrcLinks sources={statusSrc} t={t} />
            </p>
          ),
        },
        {key: 'when', label: t('rail.s.when'), body: r.when.length ? r.when.map((w, i) => <p key={i} className={i ? 'f-about-sub' : undefined}>{t.msg(w)}</p>) : <p>{t('story.none')}</p>},
        // "Is it late?" only when it is: otherwise the date tile already says there is no target to be late against
        r.late ? {key: 'late', label: t('rail.s.late'), body: <p className="is-late">{t.msg(r.late.msg)}</p>} : null,
        {key: 'who', label: t('rail.s.who'), body: r.who.length ? r.who.map((w, i) => <p key={i} className={i ? 'f-about-sub' : undefined}>{t.msg(w)}</p>) : <p>{t('story.none')}</p>},
      ]}
    />
  );
  const notes: string[] = [...(r.dq?.flags.length ? [t.msg(r.dq.flags[0].msg)] : []), ...(r.geometry ? [r.geometry_info?.attribution ? t.msg(r.geometry_info.attribution) : t('metro.osm_credit')] : [])];
  return (
    <PageFrame here={m.here}
      t={t}
      asOf={r.as_of}
      fixture={meta.data_mode === 'fixture'}
      ld={m.ld}
    >
      <PageHead
        t={t}
        crumbs={[{slug: '', name: t('nav.rail'), href: '/rail/'}]}
        mark={<RailMark label={r.kind_label ? t.msg(r.kind_label) : t('nav.rail')} />}
        title={t.named(r.name)}
        official={t.official(r.name)}
        sub={[r.kind_label ? t.msg(r.kind_label) : null, r.agency_label && r.agency !== 'rail' ? r.agency_label : null].filter(Boolean).join(t('list.dot')) || null}
        /* the tiles carry status, date and cost (with their sources): no answer line repeating them */
        answer={[]}
      />
      <KeyFacts facts={facts} t={t} />
      <div className="f-split f-split-map">
        <FrameMap label={t('frame.map_title')}>
          <TransitMap
            data={fx}
            bbox={r.bbox}
            name={r.name}
            legend={transitLegend(fx, t)}
            highways
            run={fast && !!r.geometry}
            caption={caption}
            cards={{[r.id]: {title: t.named(r.name), sub: [r.kind_label ? t.msg(r.kind_label) : null, r.facts.length_km ? t('frame.list.km', {km: num(r.facts.length_km, 0)}) : null].filter(Boolean).join(t('list.dot')) || null, chip: {kind: 'rail', status: r.status.key, late: !!r.late}, fact: approx ? t('rail.approx_route_short') : null, cost: r.cost.cost_cr ? money(t, r.cost.cost_cr * 1e7, true) : null, href: null, self: true}}}
          />
          {!r.geometry ? <p className="map-banner">{t('rail.no_route')}</p> : null}
        </FrameMap>
        {hasSteps ? (
          <Reveal className="w2t-road">
            <WhereItStands ms={r.milestones} t={t} anchors={{tenders: 's-tenders'}} />
          </Reveal>
        ) : (
          about
        )}
      </div>
      {/* the line drawn along the railway, with its stations (contract 2.44) */}
      <RoutePicture pic={r.picture} name={t.named(r.name)} t={t} />
      {dated ? (
        <div className="f-split">
          <div className="f-stack">
            {events.length ? (
              <Section id="s-ev" title={t('rail.s.events')}>
                <History items={events} t={t} keep={3} />
              </Section>
            ) : null}
            {sections.length ? (
              <Section id="s-sections" title={t('rail.s.sections')}>
                <History items={sections} t={t} plain />
              </Section>
            ) : null}
            {/* the reported work figures, folded: the "Construction" step above gives the headline ones */}
            {progress.length ? (
              <Fold id="s-progress" title={t('rail.s.progress')} meta={num(progress.length)}>
                <History items={progress} t={t} plain />
              </Fold>
            ) : null}
          </div>
          {hasSteps ? <aside className="f-aside">{about}</aside> : null}
        </div>
      ) : hasSteps ? (
        <div className="f-split">{about}</div>
      ) : null}
      {/* the Railway Board's Pink Book 2024-25: sanctioned cost, spent, the year's money, with the book's page (2.46) */}
      {pb ? <PinkBookBlock pb={pb} t={t} /> : null}
      <More t={t}>
        <Fold id="s-cost" title={t('rail.s.cost')}>
          {r.cost.lines.length ? r.cost.lines.map((l, i) => <p key={i} className={i ? 'sub' : 'f-lead'}>{t.msg(l.msg)}</p>) : null}
          {r.cost.combined ? (
            <p className={r.cost.lines.length ? 'sub combined' : 'f-lead combined'}>
              {t('rail.combined', {amount: crore(t, r.cost.combined.cost_cr), n: r.cost.combined.n ?? '—', date: r.cost.combined.date ? date(t, r.cost.combined.date) : '—'})}{' '}
              {r.cost.combined.url ? <SrcLinks sources={[{label: r.cost.combined.label ?? t('src.pib'), url: r.cost.combined.url, quote: r.cost.combined.quote}]} t={t} /> : null}
            </p>
          ) : null}
          {!r.cost.lines.length && !r.cost.combined ? <p className="gap">{t('story.none')}</p> : null}
          {rev ? (
            <p className="ct-verdict">
              {rev.comparable && rev.pct > 0 ? t('rail.revision_up', {delta: crore(t, rev.delta_cr), pct: rev.pct.toFixed(1)}) : rev.note ? t('list.note', {text: t.msg(rev.note), note: t('rail.revision_not')}) : t('rail.revision_not')}
              {r.dq?.flags.some((x) => x.flag === 'cost_spread') ? ' ' + t('rail.cost_spread_note') : ''}
            </p>
          ) : null}
          {r.lineage.length > 1 ? (
            <Reveal as="div" className="w2t-lineage">
            <figure className="cl">
              <figcaption>
                <h3>{t('rail.s.lineage')}</h3>
              </figcaption>
              <ol className="cl-rows">
                {r.lineage.map((x, i) => (
                  <li key={i} data-firm={x.combined ? 'false' : 'true'}>
                    <div className="ct-top">
                      <span>
                        <span className="ct-kind">{x.combined ? t('rail.combined_short') : t.has('costlog.kind.' + x.kind) ? t('costlog.kind.' + x.kind) : x.kind}</span>
                        <span className="ct-when">{t('list.dot')}{x.label}{x.as_of ? t('list.comma') + date(t, x.as_of) : ''}</span>
                      </span>
                      <span className="ct-amt">{crore(t, x.cost_cr)}</span>
                    </div>
                    <div className="ct-track" aria-hidden="true">
                      <div className={'ct-bar' + (x.combined ? ' unknown' : '')} style={{width: Math.max(2, (x.cost_cr / max) * 100) + '%'}} />
                    </div>
                    <p className="ct-basis">
                      {x.combined ? x.scope_note ?? t('costlog.combined') : x.header ?? (t.has('costlog.basis.' + (x.basis ?? 'unknown')) ? t('costlog.basis.' + (x.basis ?? 'unknown')) : x.basis)}
                      {x.repeated ? t('list.dot') + t('rail.repeated', {n: x.repeated, date: x.last ? date(t, x.last) : ''}) : ''} {x.url ? <SrcLinks sources={[{label: x.label, url: x.url}]} t={t} /> : null}
                    </p>
                    <Quote text={x.quote} t={t} />
                  </li>
                ))}
              </ol>
            </figure>
            </Reveal>
          ) : null}
        </Fold>
        <Fold id="s-tenders" title={t('rail.s.tenders')} meta={r.tenders.length ? String(r.tenders.length) : null}>
          <TenderList rows={r.tenders} asOf={r.as_of} emptyText={t('rail.tenders_none')} limit={5} />
        </Fold>
        {r.states[0] ? (
          <Fold title={t('project.tenders_near_fold', {place: r.states[0]})}>
            <TendersNear inFold state={r.states[0]} asOf={r.as_of} exclude={r.tenders.map((x) => x.id)} sector="rail" title="project.tenders_near" />
          </Fold>
        ) : null}
        {notes.length ? (
          <Fold title={t('frame.more.notes')} meta={String(notes.length)}>
            <ul className="f-notes">
              {notes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          </Fold>
        ) : null}
        <Fold id="s-sources" title={t('rail.s.sources')} meta={num(r.sources.length)}>
          <ul className="src-list">
            {r.sources.map((x, i) => (
              <li key={i}>
                <a href={x.url} target="_blank" rel="noopener noreferrer">
                  {x.title || t.msg(x.label)}
                </a>
                <span className="rep">
                  {t('list.dot')}{t.msg(x.label)}
                  {x.date ? t('list.dot') + date(t, x.date) : ''}
                  {x.facts.length ? t('list.dot') + t('rail.facts_n', {n: x.facts.length}) : ''}
                </span>
                {x.facts.some((f) => f.quote) ? <Quote text={x.facts.filter((f) => f.quote).map((f) => f.quote).join(' … ')} t={t} label={t('rail.quote')} /> : null}
              </li>
            ))}
          </ul>
        </Fold>
        {/* opened from the footer\'s "Report a mistake" */}
        <TellUs pageId={id} name={r.name} dataDate={r.as_of} tucked />
      </More>
      <Actions t={t}>
        <FollowRow t={t} follow={{id, kind: 'rail', title: r.name, href: railHref(id), asOf: r.as_of}} />
        <Share text={shareLine(r, t)} path={`r/${id}/`} ogPath="og/rail.png" />
      </Actions>
      <InTheNews rows={m.news} />
      <NextSteps t={t} items={[...stepsWith(t, m.next[0]), {href: '/rail/', label: t('frame.next_rail')}]} />
    </PageFrame>
  );
}
