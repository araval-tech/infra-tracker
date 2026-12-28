// A highway project page's body, from data worked out at build time (app/(en)/p/[id]/page.tsx: projectModel). Shared:
// the page renders it on the server in English, and on a build with other languages the in-page language choice
// renders it again in the browser in the reader's language (components/lang/long-tail.tsx), from the same data.
// Nothing here reads build files; everything it needs is in the model.
import type {T} from '@/i18n';
import {money, duration} from '@/i18n';
import type {ProjectView} from '@/lib/model';
import {EventLog, CostLineage, SrcLink, SrcLinks} from '@/components/evidence';
import {NhStone} from '@/components/marks';
import {TenderHistory} from '@/components/tenders/tender-history';
import {TendersNear} from '@/components/tenders/tenders-near';
import {Share} from '@/components/project/share';
import {DetailsPanel} from '@/components/project/details';
import {CostTrail} from '@/components/project/cost-trail';
import {LiveLayout} from '@/components/w2p/live-layout';
import {ProjectLive} from '@/components/w2p/project-live';
import {LeadFacts} from '@/components/w2p/lead';
import type {StatusKey} from '@/lib/status';
import {PromiseReplay} from '@/components/w2p/deadline';
import {CostLedger} from '@/components/w2p/ledger';
import {Receipts} from '@/components/w2p/receipts';
import {StoneRoad} from '@/components/w2p/stone-road';
import {FillRoute} from '@/components/w2p/fill-route';
import {deadlineLanes, ledgerRows, receipts, fillCaption, delayWords} from '@/components/w2p/facts';
import type {W2Move} from '@/components/w2p/types';
import {showsProgress, cancelledNoBar} from '@/components/project-card';
import {ProjectFacts} from '@/components/project/brief';
import {projectKeyFacts, projectSteps, projectHistory, projectNotes, projectSources} from '@/components/project/frame-data';
import {PageFrame, PageHead, Section, More, Fold, Actions, NextSteps, Summary} from '@/components/frame/frame';
import {projectSummary} from '@/lib/summary';
import {Related} from '@/components/project/related';
import type {RelatedData} from '@/lib/related-data';
import {stepsWith, type StepData} from '@/lib/next-steps-data';
import {StepList} from '@/components/frame/step-list';
import {WhereItStands} from '@/components/rail/where-it-stands';
import {History} from '@/components/frame/history';
import {RosterSection} from '@/components/frame/roster';
import {FollowRow} from '@/components/follow/feed-link';
import {TellUs} from '@/components/tellus/tell-us';
import type {HereProps} from '@/components/chrome';
import {projectHref, corridorHref} from '@/lib/paths';
import Link from '@/components/link';
import {titleOf} from '@/lib/titles';
import {BName} from '@/components/lang/official';
import type {NewsRow} from '@/lib/news-types';
import {InTheNews} from '@/components/news/in-the-news';
import {RoutePicture} from '@/components/project/route-picture';
/** a label inside a sentence: its first letter in lower case (scripts without case are unchanged) */
const lower = (x: string) => x.charAt(0).toLowerCase() + x.slice(1);

export type ProjectModel = {
  id: string;
  p: ProjectView;
  meta: {as_of: string; data_mode: string};
  /** JSON-LD (server only; null for an alias page) */
  ld: unknown;
  related: RelatedData | null;
  next: StepData[];
  feed: string | null;
  here: HereProps;
  /** the builder's own page, when the builder the page names has one (contract 2.21) */
  builderHref?: string | null;
  /** the living map's extra data (scripts/prepare-w2p.mjs): each moved tender's bid-deadline changes */
  w2?: {moves: Record<string, W2Move[]>} | null;
  /** the approved news articles about this project (lib/news.ts newsFor; English only for now) */
  news?: NewsRow[] | null;
};

export function shareLine(p: ProjectView, t: T) {
  const L = p.lead;
  const status = L?.kind === 'opened' && L.flip ? t('status.opened') : L?.kind === 'completed' ? t('status.reported_completed') : L?.kind === 'reawarded' ? t('status.reawarded') : t('status.' + p.status);
  const extra = p.late
    ? t('card.late_by', {duration: duration(t, p.late.since, p.late.as_of)}) + t('list.stop')
    : p.cost.headline
      ? money(t, p.cost.headline.amount_inr) + t('list.stop')
      : '';
  return t('project.share_text', {name: titleOf(t, p.title ?? p.name, p.title_k), status, extra}).trim();
}

export default function ProjectBody({m, t}: {m: ProjectModel; t: T}) {
  const {p, meta, id} = m;
  const pid = p.canonical ?? id;
  const name = titleOf(t, p.title ?? p.name, p.title_k);
  // a line traced where the road runs (2.46) is drawn solid like a published route; any other is approximate
  const approximate = p.geometry_basis !== 'route' && !p.approx?.traced;
  const mapGeom = p.geometry_basis === 'route' ? p.geometry : p.approx?.geometry ?? p.geometry;
  const mapBox = p.geometry_basis === 'route' ? p.bbox : p.approx?.bbox ?? p.bbox;
  const linked = p.tenders ?? [];
  const notes = projectNotes(p, t);
  const sources = projectSources(p, t);
  // the living map's pieces (components/w2p): the moving deadlines, the cost ledger, the change receipts
  const lanes = deadlineLanes(p, m.w2?.moves ?? {}, t);
  const ledger = ledgerRows(p, t);
  const rcpts = receipts(p, lanes, ledger, t);
  const history = projectHistory(p, t);
  // several verified cost figures: the ledger on one ₹ scale (the rule the old folds used); a single figure needs none
  const lineage = !ledger.length && p.costs_log && p.costs_log.rows.filter((r) => r.firm).length > 1 && !p.rich ? <CostLineage log={p.costs_log} t={t} /> : null;
  const costs = !ledger.length && p.rich && p.cost.trail.length > 1 ? <CostTrail trail={p.cost.trail} sources={p.sources} /> : lineage;
  const ledgerNote = p.rich ? t('cost.missing_award') : p.costs_log?.note && !ledger.some((r) => r.cmp?.same) ? t.msg(p.costs_log.note) : null;
  // the lead: reported, observed, promised; the newest change on record
  const facts = projectKeyFacts(p, t);
  // an opening or a completion a source reports: the date tile is what was observed, not a target
  const opened = p.lead?.kind === 'opened' || p.lead?.kind === 'completed';
  const noDate = !opened && !p.dates.scheduled_completion?.date && !(p.lead?.kind === 'reported' && p.lead.target);
  // the newest change with a value before and after (a receipt); the status tile already says how fresh the record is
  const newestRcpt = rcpts.find((r) => r.date <= p.as_of && r.dated !== false);
  const last = newestRcpt ? {date: newestRcpt.date, text: t('w2p.lead.last_change', {what: newestRcpt.what, value: newestRcpt.after.value}), href: '#' + newestRcpt.id, src: newestRcpt.after.src} : null;
  const pct = p.progress?.physical_pct ?? null;
  const fill = pct !== null && showsProgress(p.status, p.lead?.kind) && !cancelledNoBar(p.status, p.lead?.kind) ? {pct, s: p.status} : null;
  const caption = fill ? fillCaption(p, t) : null;
  const sourceList = sources.length ? (
    <ul className="f-sources">
      {sources.map((s, i) => (
        <li key={i}>
          <SrcLink s={s} t={t} />
          {s.title && s.title !== s.label ? <span>{s.title}</span> : null}
        </li>
      ))}
    </ul>
  ) : null;
  const nh = p.state_agency ? null : p.nh[0] ?? null;
  return (
    <PageFrame here={m.here}
      t={t}
      asOf={p.as_of}
      fixture={meta.data_mode === 'fixture'}
      ld={m.ld}
    >
      <LiveLayout
        kind="project"
        head={
          <>
            {/* 1. the title; 2. the lead: what was reported, what was observed, what is promised, the last change */}
            <PageHead t={t} crumbs={p.crumbs ?? []} mark={p.state_agency ? null : <NhStone nh={p.nh[0]} t={t} />} title={name} official={t.locale !== 'en' && name !== (p.title ?? p.name) ? p.official ?? p.name : null} sub={p.subtitle ? t.named(p.subtitle) : p.subtitle} answer={[]} />
            <LeadFacts facts={facts} t={t} status={p.lead?.kind === 'completed' ? (p.lead.nhai.status as StatusKey) : p.lead?.kind === 'reported' ? p.lead.status : p.status} opened={opened} noDate={noDate} delay={delayWords(p, t)} last={last} />
            {/* who is building it: company names only (the data layer withholds bare personal names) */}
            {p.builder ? (
              <p className="f-builder" data-slot="builder">
                <span className="f-builder-k">{t('facts.builder')}</span>
                {m.builderHref ? (
                  <b>
                    <Link prefetch={false} href={m.builderHref} data-slot="builder-link" lang="en">
                      {p.builder.name}
                    </Link>
                  </b>
                ) : (
                  <b lang="en">{p.builder.name}</b>
                )}
                {p.builder.basis === 'reawarded' ? (
                  <span className="f-builder-note">
                    {t('facts.builder_new')}
                    {p.builder.was ? t('list.dot') + t('facts.builder_old', {name: p.builder.was}) : ''}
                  </span>
                ) : null}
                <SrcLinks sources={p.builder.src} t={t} max={2} label />
              </p>
            ) : null}
            {/* records on one stretch (stretch_groups.py, contract 2.22): the one drawn for it, from any other */}
            {p.stretch && !p.stretch.lead && p.stretch.lead_id ? (
              <p className="f-stretch" data-slot="stretch-lead">
                {t('project.stretch_under_a')}{' '}
                {p.stretch.lead_page ? (
                  <Link prefetch={false} href={projectHref(p.stretch.lead_id)}>
                    {p.stretch.lead_name ?? p.stretch.lead_id}
                  </Link>
                ) : (
                  p.stretch.lead_name ?? p.stretch.lead_id
                )}
                {t('project.stretch_under_b', {kind: lower(t('wc.' + (p.wc && p.wc !== 'construction' ? p.wc : p.stretch.lead_wc === 'construction' ? 'construction_more' : 'construction')))})}
              </p>
            ) : null}
            <Summary t={t} lines={projectSummary(p, t)} />
            {/* no line to draw (no published route, no approximate one): no map of all India, one plain sentence instead */}
            {!mapGeom ? (
              <p className="f-nomap" data-slot="no-map">
                {t('frame.no_route', {agency: p.agency_label ?? p.agency})}
              </p>
            ) : null}
          </>
        }
        map={mapGeom ? <ProjectLive geometry={mapGeom} bbox={mapBox} approximate={approximate} name={name} fill={fill} /> : null}
      >
        {/* the route drawn with the towns, roads and rivers around it (contract 2.44) */}
        <RoutePicture pic={p.picture} name={name} t={t} />
        {/* 3. observed: the work done, drawn along the route */}
        {fill && caption ? (
          <Section id="s-work" title={t('w2p.fill.title')} className="w2-work">
            <FillRoute geometry={approximate ? null : mapGeom} pct={fill.pct} s={fill.s} caption={caption} label={t('w2p.fill.label', {pct: fill.pct % 1 ? fill.pct.toFixed(1) : fill.pct.toFixed(0)})} />
          </Section>
        ) : null}
        {/* 4. promised: every target or bid deadline that moved, replayed once per change */}
        <PromiseReplay lanes={lanes} asOf={p.as_of} />
        {/* 5. where it stands: the backend's milestone steps, the NH stone travelling to today's step */}
        {p.milestones?.steps?.length ? (
          <StoneRoad nh={nh}>
            <WhereItStands ms={p.milestones} t={t} anchors={{tenders: linked.length ? 's-tenders' : undefined}} />
          </StoneRoad>
        ) : (
          <StepList steps={projectSteps(p, t)} t={t} />
        )}
        {/* the other contracts of a stretch this record is drawn for (contract 2.22) */}
        {p.stretch?.lead && p.stretch.others?.length ? (
          <Section id="s-stretch" title={t('project.stretch_title', {n: p.stretch.others.length})}>
            <ul className="b-list" data-slot="stretch-others">
              {p.stretch.others.map((o) => {
                const meta = [t('wc.' + (o.work_class ?? 'construction')), o.status ? t('project.stretch_status.' + o.status) : null, o.year ? String(o.year) : null].filter(Boolean).join(t('list.dot'));
                const body = (
                  <>
                    <BName t={t} name={o.name} />
                    <span className="b-meta">{meta}</span>
                  </>
                );
                return <li key={o.id}>{o.page ? <Link prefetch={false} className="b-row" href={projectHref(o.id)}>{body}</Link> : <span className="b-row">{body}</span>}</li>;
              })}
            </ul>
          </Section>
        ) : null}
        {/* a state expressway's contract packages as published sources list them (contract 2.23) */}
        <RosterSection r={p.roster} t={t} />
        {/* 6. the cost ledger, then each change on its own receipt */}
        {ledger.length > 1 ? <CostLedger rows={ledger} note={ledgerNote} /> : null}
        <Receipts items={rcpts} t={t} />
        {/* 7. history by date, with the standing details beside it */}
        <div className="f-split w2-split">
          <Section id="s-history" title={t('frame.history.title')}>
            <History items={history} t={t} />
          </Section>
          <aside className="f-aside">
            <ProjectFacts p={p} t={t} />
            {p.official && p.official !== p.title ? (
              <details className="fold-line f-official">
                <summary>{t('project.official_name')}</summary>
                <p>{p.official}</p>
              </details>
            ) : null}
          </aside>
        </div>
        {/* 8. folded: tenders, caveats, unverified matches, sources */}
        <More t={t}>
          {costs ? <Fold title={t('frame.more.cost')}>{costs}</Fold> : null}
          {linked.length ? (
            <Fold id="s-tenders" title={t('project.tenders_history')} meta={String(linked.length)}>
              <TenderHistory rows={linked} />
            </Fold>
          ) : null}
          {p.area?.state ? (
            <Fold title={t('project.tenders_near_fold', {place: p.area.district ?? p.area.state})}>
              <TendersNear inFold state={p.area.state} district={p.area.district} asOf={p.as_of} exclude={linked.map((x) => x.id)} title="project.tenders_near" headingLevel={3} />
            </Fold>
          ) : null}
          {p.events_log?.length ? <EventLog events={p.events_log} t={t} costs={p.costs_log?.rows ?? []} collapsed /> : null}
          {notes.length ? (
            <Fold title={t('frame.more.notes')} meta={String(notes.length)}>
              <ul className="f-notes">
                {notes.map((n, i) => (
                  <li key={i}>
                    {n.text} <SrcLinks sources={n.sources} t={t} />
                  </li>
                ))}
              </ul>
            </Fold>
          ) : null}
          {/* the pages around this one: its corridor, NH, state, district tenders, sister packages, neighbours */}
          <Related data={m.related} t={t} />
          {/* every source, once: inside the raw-data fold when there is one (it is where the sources are looked for) */}
          {p.details ? (
            <DetailsPanel path={p.details} asOf={p.as_of}>
              {sourceList}
            </DetailsPanel>
          ) : sources.length ? (
            <Fold title={t('frame.more.sources')} meta={String(sources.length)}>
              {sourceList}
            </Fold>
          ) : null}
          {/* opened from the footer's "Report a mistake" (no row of its own) */}
          <TellUs pageId={pid} name={name} dataDate={p.as_of ?? meta.as_of} tucked />
        </More>
        {/* 9. follow, share */}
        <Actions t={t}>
          <FollowRow t={t} follow={{id: pid, kind: 'project', title: name, href: projectHref(pid), asOf: p.as_of ?? meta.as_of}} feed={m.feed} />
          <Share text={shareLine(p, t)} path={`p/${pid}/`} ogPath={p.older ? 'og/older.png' : `og/${pid}.png`} />
        </Actions>
        <InTheNews rows={m.news} />
        <NextSteps t={t} items={[...(p.crumbs?.length && p.crumbs[p.crumbs.length - 1].page !== false ? [{href: corridorHref(p.crumbs[p.crumbs.length - 1].slug), label: t('frame.next_corridor', {name: p.crumbs[p.crumbs.length - 1].name})}] : []), ...stepsWith(t, m.next).slice(0, 1)]} />
      </LiveLayout>
    </PageFrame>
  );
}
