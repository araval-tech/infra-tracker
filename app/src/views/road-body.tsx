// A state highway or city road record's body (app/(en)/s/[id]/page.tsx renders it; on a build with other languages
// the in-page language choice renders it again in the browser, components/lang/long-tail.tsx). Reads no build files.
import {num, money} from '@/i18n';
import {STATUS_KEYS} from '@/lib/status';
import {roadStatusKey, tenderDerived, type RoadCard} from '@/lib/roads';
import {roadHref, stateRoadsHref, tendersHref} from '@/lib/paths';
import Link from '@/components/link';
import {SrcLinks, Quote} from '@/components/evidence';
import {RoadMark} from '@/components/marks';
import {LiveLayout} from '@/components/w2p/live-layout';
import {OverlayLive} from '@/components/w2p/overlay-live';
import type {LegendItem} from '@/components/project/overlay-map';
import {Share} from '@/components/project/share';
import type {Overlay} from '@/components/map/india-map';
import {TellUs} from '@/components/tellus/tell-us';
import {WhereItStands} from '@/components/rail/where-it-stands';
import {PageFrame, PageHead, KeyFacts, Section, More, Fold, Actions, About, NextSteps, type KeyFact} from '@/components/frame/frame';
import {History, type HistoryItem} from '@/components/frame/history';
import {roadType, usd, roadDate, kmText} from '@/components/roads/labels';
import type {Src} from '@/lib/model-extra';
import type {T, BeMsg} from '@/i18n';
import type {HereProps} from '@/components/chrome';
import {BName} from '@/components/lang/official';


// One state highway or city road record (contract 2.15): the shared page frame, "Where it stands", the dated facts,
// costs as published (₹ and US$ never mixed), linked tenders and every source. Notes say plainly when the record is
// known only from tender notices, when no route is mapped, and when the line drawn is approximate.
export type RoadModel = {id: string; c: RoadCard; meta: {as_of: string; data_mode: string}; ld: unknown; stateRow: {name: string | null; slug: string} | null; /** the record ids that have a page (parent, packages) */ pages: string[]; tState: string | null; here: HereProps; /** the agency's page (contract 2.21) */ agency?: {href: string; label: string} | null; /** the share card in the page's language (src/lib/seo.ts, ogImage) */ og?: string};

export const crore = (t: T, cr: number) => money(t, cr * 1e7, true);
export const srcOf = (c: RoadCard, t: T): Src[] => (c.sources ?? []).filter((s) => s.url).map((s) => ({label: s.label ?? t('project.source'), url: s.url!, title: s.title ?? null}));

/** The words of the page's head, in the page's language. */
export function roadView(c: RoadCard, t: T) {
  const r = c.row;
  const official = c.name ?? r.n;
  const name = t.named(official);
  const st = c.status ?? {};
  const late = !!(st.late || r.late);
  const statusWord = st.label ? t.msg(st.label) : r.sl ?? t('frame.not_known');
  const type = roadType(t, r);
  const place = c.plain?.where?.text ? t.msg(c.plain.where as BeMsg) : [r.ci, r.st].filter(Boolean).map((x) => t.place(x)).join(t('list.comma'));
  const costCr = c.plain?.cost?.cost_cr ?? r.cr;
  const costText = costCr ? crore(t, costCr) : r.usd ? usd(t, r.usd.m) : null;
  return {c, r, name, official, st, late, statusWord, type, place, costCr, costText};
}

export default function RoadBody({m, t}: {m: RoadModel; t: T}) {
  const {id, meta} = m;
  const {c, r, name, official, st, late, statusWord, type, place, costCr, costText} = roadView(m.c, t);
  const sk = roadStatusKey(st.key ?? r.s, late);
  const sources = srcOf(c, t);
  const stateRow = m.stateRow;
  const approx = c.geometry_info?.approximate !== false;
  const when = c.plain?.when ?? {};
  const programme = r.k === 'programme';
  const lateDays = st.late_by_days ?? r.ld;


  // ---- 2. key facts
  // the status tile names where the status comes from when that is not the record's own main source
  const stSrc = typeof c.status_source === 'string' ? c.status_source : (c.status_source?.label ?? st.source_label ?? null);
  const finished = when.completed ?? r.done;
  const due = when.scheduled_completion ?? r.due;
  const dateFact: KeyFact = finished
    ? {key: 'date', label: t(programme ? 'roads.fact.closed' : 'roads.fact.finished'), value: roadDate(t, finished)}
    : due
      ? {key: 'date', label: t(programme ? 'roads.fact.closes' : late || due < c.as_of ? 'frame.fact.was_due' : 'frame.fact.due'), value: roadDate(t, due), note: late ? (lateDays ? t('roads.late_days', {n: num(lateDays)}) : t('browse.late_word')) : null, tone: late ? 'late' : undefined}
      : {key: 'date', label: t('frame.fact.finish'), value: null, note: t('frame.note.no_date')};
  const costLine = c.plain?.cost?.lines?.[0];
  const pct = when.progress_pct;
  const facts: KeyFact[] = [
    {
      key: 'status',
      label: t('frame.fact.status'),
      value: statusWord,
      note: [stSrc ? t('project.status_from', {source: stSrc}) : null, typeof pct === 'number' ? t('roads.progress', {pct: num(pct, pct % 1 ? 1 : 0)}) + (when.progress_as_of ? t('list.comma') + t('frame.note.as_of', {date: roadDate(t, when.progress_as_of) ?? ''}) : '') : null].filter(Boolean).join(t('list.dot')) || null,
      bar: typeof pct === 'number' ? {pct: Math.max(0, Math.min(100, pct)), s: sk} : null,
      sources: sources.slice(0, 1),
    },
    dateFact,
    {
      key: 'cost',
      label: t('frame.fact.cost'),
      value: costText,
      note: costCr ? (costLine?.params?.label ? String(costLine.params.label) : null) : r.usd ? t('roads.usd_note.' + r.usd.w) : t('roads.cost_none'),
    },
    {key: 'length', label: t('frame.list.col.length'), value: kmText(t, c.facts?.length_km ?? r.km), note: (c.facts?.sh_numbers ?? r.sh).length ? (c.facts?.sh_numbers ?? r.sh).map((n) => 'SH-' + n).join(', ') : type},
  ];

  // ---- map and the plain notes a reader must not miss
  const overlay: Overlay = {
    colour: 'status',
    lines: {type: 'FeatureCollection', features: c.geometry ? [{type: 'Feature', properties: {id: c.id, s: STATUS_KEYS.indexOf(sk), a: approx ? 1 : 0, tip: approx ? t('roads.approx_tip') : name}, geometry: c.geometry}] : []},
    attribution: t('map.osm_credit'),
  };
  const legend: LegendItem[] = c.geometry ? [{kind: approx ? 'approx' : 'exact', label: approx ? t('map.legend_approx') : t('map.legend_exact')}] : [];
  const fromTenders = tenderDerived(c);
  const flags = (c.data_quality?.flags ?? []).filter((f) => f.text).map((f) => t.msg(f as BeMsg));
  const routeNote = !c.geometry ? t('roads.no_route') : approx ? (c.geometry_info?.note ? t('roads.approx_route', {how: t.msg(c.geometry_info.note)}) : t('roads.approx_route_plain')) : null;

  // ---- dated facts, oldest first
  const events: HistoryItem[] = (c.events ?? [])
    .filter((e) => e.title)
    .map((e) => ({
      date: e.date && /^\d{4}/.test(e.date) ? e.date.slice(0, 10) : '',
      kind: e.date_kind === 'planned' ? ('planned' as const) : e.date_kind === 'reported' ? ('reported' as const) : ('actual' as const),
      text: t.msg(e.title),
      note: e.verified === false ? t('roads.unverified') : null,
      sources: e.source_url ? [{label: e.source_label ?? t('project.source'), url: e.source_url, quote: e.evidence ?? null}] : [],
    }))
    .sort((a, b) => (a.date || '9999').localeCompare(b.date || '9999'));

  const who = c.plain?.who;
  const about = (
    <About
      id="s-facts"
      title={t('frame.about')}
      rows={[
        {key: 'what', label: t('rail.s.what'), body: <p>{c.plain?.what?.text ? t.msg(c.plain.what as BeMsg) : type}</p>},
        place ? {key: 'where', label: t('rail.s.where'), body: (<><p>{place}</p>{c.plain?.where?.constituencies_text ? <p className="f-about-sub">{t.msg(c.plain.where.constituencies_text)}</p> : null}</>)} : null,
        {
          key: 'who',
          label: t('rail.s.who'),
          body: (
            <>
              <p>{who?.text ? t.msg(who as BeMsg) : c.agency_long ?? r.ag ?? t('story.none')}</p>
              {c.agency_long && c.agency_long !== r.ag ? <p className="f-about-sub">{t('roads.agency_long', {short: r.ag ?? c.agency ?? '', long: c.agency_long})}</p> : null}
              {who?.contractor_withheld ? <p className="f-about-sub">{t('roads.contractor_withheld')}</p> : null}
              {who?.lender?.text ? <p className="f-about-sub">{t.msg(who.lender as BeMsg)}</p> : null}
            </>
          ),
        },
        {key: 'when', label: t('rail.s.when'), body: when.lines?.length ? when.lines.map((w, i) => <p key={i} className={i ? 'f-about-sub' : undefined}>{t.msg(w as BeMsg)}</p>) : <p>{t('roads.when_none')}</p>},
        st.late_text ? {key: 'late', label: t('rail.s.late'), body: <p className={late ? 'is-late' : undefined}>{t.msg(st.late_text)}</p>} : null,
        c.parent?.id && c.parent.name
          ? {key: 'parent', label: t('roads.part_of'), body: <p>{m.pages.includes(c.parent!.id!) ? <Link href={roadHref(c.parent.id!)}>{t.named(c.parent.name)}</Link> : t.named(c.parent.name)}</p>}
          : null,
      ]}
    />
  );
  const stands = <WhereItStands ms={c.milestones} t={t} anchors={{tenders: 's-tenders'}} />;
  const hasSteps = !!c.milestones?.steps?.length;
  const packages = (c.packages ?? []).filter((p) => p.id && p.name);
  const lender = c.lender;
  const amounts = Object.entries(lender?.amounts_usd_m ?? {}).filter(([, a]) => a && typeof a.usd_m === 'number');
  const lineage = (c.cost_lineage ?? []).filter((x) => typeof x.cost_cr === 'number');
  const costLines = c.plain?.cost?.lines ?? [];
  const tenders = c.tenders ?? [];
  const tState = m.tState;
  const crumbs = [
    {slug: '', name: t('nav.highways'), href: '/highways/'},
    {slug: '', name: t('roads.title'), href: stateRoadsHref()},
    ...(stateRow ? [{slug: '', name: stateRow.name ? t.place(stateRow.name) : t('browse.rail_other'), href: stateRoadsHref(stateRow.slug)}] : []),
  ];
  return (
    <PageFrame here={m.here}
      t={t}
      asOf={c.as_of}
      fixture={meta.data_mode === 'fixture'}
      ld={m.ld}
    >
      <LiveLayout
        kind="road"
        head={
          <>
            <PageHead t={t} crumbs={crumbs} mark={<RoadMark cap={r.l === 'cr' ? t('roads.mark_city') : t('roads.mark_sh')} n={r.sh[0] ?? null} label={r.sh[0] ? t('roads.mark_label_sh', {n: r.sh[0]}) : t(r.l === 'cr' ? 'roads.layer.cr' : 'roads.layer.sh')} />} title={name} official={t.official(official)} sub={[type, c.agency_long ?? r.ag, place].filter(Boolean).join(t('list.dot')) || null} answer={[]} />
            <KeyFacts facts={facts} t={t} />
            {fromTenders || routeNote || flags.length ? (
              <aside className="f-nomap f-care" data-slot="road-notes" aria-label={t('roads.care_label')}>
                <ul>
                  {fromTenders ? <li data-note="tender">{t('roads.from_tenders')}</li> : null}
                  {routeNote ? <li data-note={c.geometry ? 'approx' : 'no-route'}>{routeNote}</li> : null}
                  {flags.map((f, i) => (
                    <li key={i}>{f}</li>
                  ))}
                </ul>
              </aside>
            ) : null}
          </>
        }
        map={c.geometry ? <OverlayLive overlay={overlay} bbox={c.bbox} name={name} legend={legend} cards={{[c.id]: {title: name, sub: [type, kmText(t, r.km)].filter(Boolean).join(t('list.dot')) || null, chip: {kind: 'status', s: sk, label: statusWord}, fact: approx ? t('roads.approx_tip') : null, cost: costText, href: null, self: true}}} /> : null}
      >
        {c.geometry ? (hasSteps ? stands : about) : null}
        <div className={'f-split' + (c.geometry ? '' : ' f-split-first')}>
          <div className="f-stack">
            {!c.geometry && hasSteps ? stands : null}
            {events.length ? (
              <Section id="s-ev" title={t('roads.s.events')}>
                <History items={events} t={t} />
              </Section>
            ) : null}
            {packages.length ? (
              <Section id="s-packages" title={t('roads.s.packages', {n: packages.length})}>
                <ul className="b-list">
                  {packages.map((p) => {
                    const inner = (
                      <>
                        <BName t={t} name={p.name ?? ''} />
                        <span className="b-meta">{[p.status && t.has('roads.status.' + p.status) ? t('roads.status.' + p.status) : null, kmText(t, p.length_km), p.cost_cr ? crore(t, p.cost_cr) : null].filter(Boolean).join(t('list.dot'))}</span>
                      </>
                    );
                    return <li key={p.id}>{m.pages.includes(p.id!) ? <Link className="b-row" href={roadHref(p.id!)}>{inner}</Link> : <span className="b-row">{inner}</span>}</li>;
                  })}
                </ul>
              </Section>
            ) : null}
            {!events.length && !packages.length && !(!c.geometry && hasSteps) ? about : null}
          </div>
          {events.length || packages.length || (!c.geometry && hasSteps) ? (c.geometry && !hasSteps ? null : <aside className="f-aside">{about}</aside>) : null}
        </div>
        <More t={t}>
          <Fold id="s-cost" title={t('rail.s.cost')}>
            {costLines.length ? costLines.map((l, i) => <p key={i} className={i ? 'sub' : 'f-lead'}>{t.msg(l as BeMsg)}</p>) : <p className="gap">{t('roads.cost_none_long')}</p>}
            {(c.cost_comparisons ?? []).filter((x) => x.text).map((x, i) => (
              <p key={i} className="ct-verdict">{t.msg(x as BeMsg)}</p>
            ))}
            {amounts.length ? (
              <>
                <ul className="f-notes" data-slot="usd">
                  {amounts.map(([k, a]) => (
                    <li key={k}>
                      {t.has('roads.usd_kind.' + k) ? t('roads.usd_kind.' + k) : k.replace(/_/g, ' ')}: <b>{usd(t, a!.usd_m!)}</b>
                      {a!.lender ? ` (${a!.lender})` : ''} {a!.url ? <SrcLinks sources={[{label: a!.lender ?? t('project.source'), url: a!.url, quote: a!.quote ?? null}]} t={t} /> : null}
                    </li>
                  ))}
                  {typeof lender?.disbursed_pct === 'number' ? <li>{lender.disbursed_as_of ? t('list.paren', {text: t('roads.disbursed', {pct: num(lender.disbursed_pct, lender.disbursed_pct % 1 ? 1 : 0)}), note: t('frame.note.as_of', {date: roadDate(t, lender.disbursed_as_of) ?? ''})}) : t('roads.disbursed', {pct: num(lender.disbursed_pct, lender.disbursed_pct % 1 ? 1 : 0)})}</li> : null}
                </ul>
                <p className="sub">{t('roads.usd_keep')}</p>
              </>
            ) : null}
            {lineage.length > 1 ? (
              <ol className="f-notes" data-slot="lineage">
                {lineage.map((x, i) => (
                  <li key={i}>
                    <b>{crore(t, x.cost_cr!)}</b>{t('list.dot')}{x.label ? t.msg(x.label) : x.kind}
                    {x.as_of ? t('list.comma') + roadDate(t, x.as_of) : ''} {x.source_url ? <SrcLinks sources={[{label: x.source_label ?? t('project.source'), url: x.source_url}]} t={t} /> : null}
                    <Quote text={x.evidence} t={t} />
                  </li>
                ))}
              </ol>
            ) : null}
          </Fold>
          <Fold id="s-tenders" title={t('rail.s.tenders')} meta={tenders.length ? String(tenders.length) : null}>
            {tenders.length ? (
              <ul className="f-notes" data-slot="road-tenders">
                {tenders.map((x, i) => (
                  <li key={x.tender_id ?? i}>
                    {x.title}
                    <span className="sub" style={{display: 'block'}}>
                      {[x.org, x.published_at ? t('roads.tender_published', {date: roadDate(t, x.published_at) ?? ''}) : null, x.closing_at ? t('ms.closes', {date: roadDate(t, x.closing_at) ?? ''}) : null, x.tender_id ? t('roads.tender_id', {id: x.tender_id}) : null].filter(Boolean).join(t('list.dot'))}
                    </span>
                    {x.status !== 'accepted' ? <span className="sub" style={{display: 'block'}}>{t('roads.tender_review')}</span> : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="gap">{t('roads.tenders_none')}</p>
            )}
            {tState ? (
              <p className="sub">
                <Link href={tendersHref(tState)}>{t('roads.tenders_state', {state: r.st!})}</Link>
              </p>
            ) : null}
          </Fold>
          <Fold id="s-sources" title={t('rail.s.sources')} meta={num((c.sources ?? []).length)}>
            {(c.sources ?? []).length ? (
              <ul className="src-list">
                {(c.sources ?? []).map((x, i) => {
                  const quotes = [...new Set((x.facts ?? []).map((f) => f.quote).filter((q): q is string => !!q))];
                  return (
                    <li key={i}>
                      {x.url ? (
                        <a href={x.url} target="_blank" rel="noopener noreferrer">
                          {x.title || t.msg(x.label_i18n ?? x.label)}
                        </a>
                      ) : (
                        x.title || t.msg(x.label_i18n ?? x.label)
                      )}
                      <span className="rep">
                        {t('list.dot')}{t.msg(x.label_i18n ?? x.label)}
                        {x.tier && t.has('roads.tier.' + x.tier) ? t('list.dot') + t('roads.tier.' + x.tier) : ''}
                        {x.facts?.length ? t('list.dot') + t('rail.facts_n', {n: x.facts.length}) : ''}
                      </span>
                      {quotes.length ? <Quote text={quotes.slice(0, 6).join(' … ')} t={t} label={t('rail.quote')} /> : null}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="gap">{t('story.none')}</p>
            )}
            {c.geometry ? <p className="sub">{c.geometry_info?.attribution ? t.msg(c.geometry_info.attribution) : t('metro.osm_credit')}</p> : null}
          </Fold>
          {/* opened from the footer\'s "Report a mistake" */}
          <TellUs pageId={id} name={name} dataDate={c.as_of} tucked />
        </More>
        <Actions t={t}>
          <Share text={t('roads.share_text', {name, status: statusWord})} path={t.href(`/s/${id}/`)} ogPath={m.og ?? 'og/state-roads.png'} />
        </Actions>
        <NextSteps t={t} items={[stateRow ? {href: stateRoadsHref(stateRow.slug), label: t('roads.next_state', {state: stateRow.name ?? t('browse.rail_other')})} : null, {href: stateRoadsHref(), label: t('roads.next_all')}, tState ? {href: tendersHref(tState), label: t('roads.tenders_state', {state: r.st!})} : null, m.agency ? {href: m.agency.href, label: t('firms.next_agency', {agency: m.agency.label})} : null]} />
      </LiveLayout>
    </PageFrame>
  );
}
