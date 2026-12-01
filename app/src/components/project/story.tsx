// The plain-language story card: What → Where → Status → When ready → Is it late → Cost → So far → Next.
// Server-rendered; the timeline, cost trail, map, share and details are small client islands.
import Link from '@/components/link';
import type {ProjectView, StoryItem} from '@/lib/model';
import type {T} from '@/i18n';
import {money, date, duration, num, daySpan} from '@/i18n';
import {StatusChip, SourceLink, ProgressBar} from '../ui';
import {showsProgress} from '../project-card';
import {Term} from '../term';
import {Alert, Info} from '../icons';
import {placeHref} from '@/lib/paths';
import {Timeline} from './timeline';
import {rich} from '../rich';
import {CostTrail} from './cost-trail';
import {fmtParamsClient} from './params';
import {StorySections, CostLineage} from '../evidence';
import {corridorHref} from '@/lib/paths';

export const fmtParams = fmtParamsClient;

function storyText(t: T, group: 'happened' | 'next', it: StoryItem) {
  if (it.key === 'source_title' && it.title) return t.msg(it.title);
  return t(`${group}.${it.key}`, fmtParams(t, it.params));
}

function ModeText({p, t}: {p: ProjectView; t: T}) {
  if (!p.mode.key) return <>{t('project.mode_unknown')}</>;
  const text = t('mode.' + p.mode.key, {raw: p.mode.raw ?? ''});
  const m = /^(.*)\(([^)]+)\)\s*$/.exec(text);
  const g = t('mode_glossary.' + p.mode.key);
  return (
    <>
      {t('project.built_by', {agency: p.agency})}{' '}
      {m ? (
        <>
          {m[1]}
          <span className="nowrap">
            (<Term k={g}>{m[2]}</Term>){t('list.stop')}
          </span>
        </>
      ) : (
        text + t('list.stop')
      )}
    </>
  );
}

export function StoryCard({p, t, src}: {p: ProjectView; t: T; src: (id: string | null | undefined) => React.ReactNode}) {
  const nh = p.nh.length ? t('project.what_nh', {nh: p.nh.join(', ')}) : '';
  const lanes = p.lanes ? (t.has('project.lanes.' + p.lanes) ? t('project.lanes.' + p.lanes) : t('project.lanes.other', {lanes: p.lanes})) : '';
  const km = p.length_km ? num(p.length_km, p.length_km % 1 ? 1 : 0) : '';
  const whatKey = !p.length_km ? 'no_length' : /maintenance/i.test(p.project_type ?? '') ? 'maintenance' : lanes ? 'widening' : 'generic';
  const whatText = t('project.what_body.' + whatKey, {km, nh, lanes});
  const statusRaw = p.status_raw;

  // when ready
  let ready: React.ReactNode;
  const sched = p.dates.scheduled_completion?.date;
  if (p.ready.kind === 'done') ready = t('project.ready.done');
  else if (p.ready.kind === 'floor' && p.ready.date) ready = t('project.ready.floor', {date: date(t, p.ready.date)});
  else if (p.ready.kind === 'scheduled' && p.ready.date)
    ready = p.late ? t('project.ready.scheduled_passed', {date: date(t, p.ready.date)}) : t('project.ready.scheduled', {date: date(t, p.ready.date)});
  else ready = t('project.ready.none');

  // is it late
  let late: React.ReactNode;
  if (p.late) late = <span className="late">{t('project.late_answer.late', {duration: duration(t, p.late.since, p.late.as_of, 'obl'), date: date(t, p.late.since)})}</span>;
  else if (p.status === 'uc_on_time' && sched) late = t('project.late_answer.on_time', {left: duration(t, p.as_of, sched, 'long'), date: date(t, sched)});
  else if (p.status === 'approved' || p.status === 'awarded') late = t('project.late_answer.not_started');
  else if (p.status === 'completed' || p.status === 'open_pending') late = t('project.late_answer.done');
  else late = t('project.late_answer.unknown');

  const cost = p.cost;
  const head = cost.headline;
  const comparableVerdict =
    cost.trail.length < 2
      ? t('project.cost_compare_single')
      : cost.comparable && cost.overrun_inr !== null
        ? t('project.cost_compare_ok', {delta: money(t, Math.abs(cost.overrun_inr)), pct: (cost.overrun_pct ?? 0).toFixed(1) + '%'}) + (cost.compare?.note ? ' ' + cost.compare.note : '')
        : t('project.cost_compare_not');

  return (
    <div className="story-card">
      <section className="sec" aria-labelledby="s-what">
        <h2 id="s-what">{t('project.what')}</h2>
        <p className="answer">{whatText}</p>
        <p className="sub">
          <ModeText p={p} t={t} /> {src(p.mode.source)}
          {p.mode_conflict ? <> {t('project.mode_conflict', {nhai: p.mode_conflict.raw ?? ''})} {src(p.mode_conflict.source)}</> : null}
        </p>
        {p.field && t.has('project.field.' + p.field) ? <p className="sub">{t('project.field.' + p.field)}</p> : null}
        {p.contractor ? <p className="sub">{t('project.contractor', {name: p.contractor})}</p> : null}
        {p.unit ? <p className="sub">{t.msg(p.unit)}</p> : null}
      </section>

      <section className="sec" aria-labelledby="s-where">
        <h2 id="s-where">{t('project.where')}</h2>
        <p className="answer">{p.states.join(', ')}</p>
        <dl>
          {p.districts.length ? (
            <>
              <dt>{t('project.districts')}</dt>
              <dd className="place-links">
                {p.districts.map((d) => (
                  <Link prefetch={false} key={d} href={placeHref('district', d)} title={t('project.see_place', {place: d})}>
                    {d}
                  </Link>
                ))}
              </dd>
            </>
          ) : null}
          {p.constituencies.length ? (
            <>
              <dt>{t('project.constituencies')}</dt>
              <dd className="place-links">
                {p.constituencies.map((c) => (
                  <Link prefetch={false} key={c} href={placeHref('pc', c)} title={t('project.see_place', {place: c})}>
                    {c}
                  </Link>
                ))}
              </dd>
            </>
          ) : null}
        </dl>
      </section>

      <section className="sec" aria-labelledby="s-status">
        <h2 id="s-status">{t('project.status')}</h2>
        <div>
          <StatusChip s={p.status} t={t} big />
        </div>
        {statusRaw ? (
          <p className="sub">
            {t('project.status_as_of', {raw: statusRaw, date: date(t, p.as_of)})} {src(p.status_source)}
            {p.status === 'open_pending' ? (
              <>
                {' '}
                <Term k="PCC" />
              </>
            ) : null}
          </p>
        ) : null}
        {p.progress?.physical_pct !== null && p.progress?.physical_pct !== undefined && showsProgress(p.status, p.lead?.kind) ? (
          <div className="progress-big">
            <ProgressBar pct={p.progress.physical_pct} s={p.status} label={t('a11y.progress', {pct: p.progress.physical_pct.toFixed(0)})} />
            <div className="lbl">
              <span>{p.state_agency ? t('project.progress_dated', {pct: p.progress.physical_pct.toFixed(p.progress.physical_pct % 1 ? 1 : 0), date: date(t, p.progress.as_of)}) : t('project.progress', {pct: p.progress.physical_pct.toFixed(p.progress.physical_pct % 1 ? 1 : 0)})}</span>
              {p.progress.financial_pct !== null ? <span>{t('project.progress_financial', {pct: p.progress.financial_pct.toFixed(0)})}</span> : null}
            </div>
          </div>
        ) : null}
      </section>

      <section className="sec" aria-labelledby="s-when">
        <h2 id="s-when">{t('project.when')}</h2>
        <p className="answer big">
          {ready} {src(p.ready.source)}
        </p>
        {p.dates.appointed ? (
          <p className="sub">
            {t('timeline.appointed')}: {date(t, p.dates.appointed.date)} (<Term k="APPOINTED" />)
          </p>
        ) : null}
      </section>

      <section className="sec" aria-labelledby="s-late">
        <h2 id="s-late">{t('project.late')}</h2>
        <p className="answer big">{late}</p>
        {p.slip && p.slip.extensions > 0 ? (
          <p className="sub">
            {t('project.late_answer.slip', {n: p.slip.extensions, span: daySpan(t, p.slip.days)})} <Term k="CORRIGENDUM" />
          </p>
        ) : null}
        <Timeline items={p.timeline} late={p.late} asOf={p.as_of} />
      </section>

      <section className="sec" aria-labelledby="s-cost">
        <h2 id="s-cost">{t('project.cost')}</h2>
        <p className="answer big">
          {head
            ? head.key === 'sanctioned'
              ? t('project.cost_headline.sanctioned', {amount: money(t, head.amount_inr)})
              : head.key === 'listed' && head.agency !== 'NHAI'
                ? t('project.cost_headline.listed', {agency: head.agency ?? p.agency, amount: money(t, head.amount_inr)})
                : t('project.cost_headline.nhai_listed', {amount: money(t, head.amount_inr)})
            : t('project.cost_headline.none')}{' '}
          {head ? src(head.source) : null}
        </p>
        {head && head.key !== 'sanctioned' && p.agency === 'NHAI' ? (
          <p className="sub">
            <Term k="TCC" />
          </p>
        ) : null}
        {cost.per_km_inr ? <p className="sub">{t('project.per_km', {amount: money(t, cost.per_km_inr)})}</p> : null}
        {cost.trail.length > 1 ? <CostTrail trail={cost.trail} sources={p.sources} /> : null}
        {cost.trail.length ? <p className="ct-verdict">{comparableVerdict}</p> : null}
      </section>

      {p.happened.length ? (
        <section className="sec" aria-labelledby="s-happened">
          <h2 id="s-happened">{t('project.happened')}</h2>
          <ul className="story-list">
            {p.happened.map((h, i) => (
              <li key={i}>
                <time dateTime={h.date ?? undefined}>{h.date ? date(t, h.date, h.precision) : ''}</time>
                <div>
                  <p>
                    {storyText(t, 'happened', h)}
                    {h.key.startsWith('extended') ? (
                      <>
                        {' '}
                        <Term k="CORRIGENDUM" />
                      </>
                    ) : null}
                    {h.key.startsWith('tender') ? (
                      <>
                        {' '}
                        <Term k="TENDER" />
                      </>
                    ) : null}
                    {h.key === 'loa' ? (
                      <>
                        {' '}
                        <Term k="LOA" />
                      </>
                    ) : null}{' '}
                    {src(h.source)}
                  </p>
                  {h.key === 'source_title' && h.kind === 'reported' ? <p className="rep">{t('project.date_kind.reported')}</p> : null}
                </div>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="sec" aria-labelledby="s-next">
        <h2 id="s-next">{t('project.next')}</h2>
        <ul className="story-list">
          {p.next.map((n, i) => (
            <li key={i}>
              <time dateTime={n.date ?? undefined}>{n.date ? date(t, n.date) : ''}</time>
              <p>
                {storyText(t, 'next', n)} {n.source ? src(n.source) : null}
              </p>
            </li>
          ))}
        </ul>
      </section>

      {p.flags.length ? (
        <section className="sec" aria-labelledby="s-flags">
          <h2 id="s-flags">{t('project.flags')}</h2>
          <ul className="flags">
            {p.flags.map((f, i) => (
              <li key={i}>
                {f.key.startsWith('location') || f.key === 'awards_hidden' || f.key === 'nhai_stage_list_old' || f.key === 'note' ? <Info /> : <Alert />}
                <p>
                  {f.msg ? t.msg(f.msg) : t('flags.' + f.key, fmtParams(t, f.params))} {f.source ? src(f.source) : null}
                </p>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

export function sourceRenderer(p: ProjectView, t: T) {
  return (id: string | null | undefined) => (id ? <SourceLink src={p.sources[id]} t={t} compact /> : null);
}

function HappenedList({items, t, src}: {items: StoryItem[]; t: T; src: (id: string | null | undefined) => React.ReactNode}) {
  return (
    <ul className="story-list">
      {items.map((h, i) => (
        <li key={i}>
          <time dateTime={h.date ?? undefined}>{h.date ? date(t, h.date, h.precision) : ''}</time>
          <div>
            <p>
              {storyText(t, 'happened', h)}
              {h.key.startsWith('extended') ? (
                <>
                  {' '}
                  <Term k="CORRIGENDUM" />
                </>
              ) : null}
              {h.key.startsWith('tender') ? (
                <>
                  {' '}
                  <Term k="TENDER" />
                </>
              ) : null}
              {h.key === 'loa' ? (
                <>
                  {' '}
                  <Term k="LOA" />
                </>
              ) : null}{' '}
              {src(h.source)}
            </p>
            {h.key === 'source_title' && h.kind === 'reported' ? <p className="rep">{t('project.date_kind.reported')}</p> : null}
          </div>
        </li>
      ))}
    </ul>
  );
}
function NextList({items, t, src}: {items: StoryItem[]; t: T; src: (id: string | null | undefined) => React.ReactNode}) {
  return (
    <ul className="story-list">
      {items.map((n, i) => (
        <li key={i}>
          <time dateTime={n.date ?? undefined}>{n.date ? date(t, n.date) : ''}</time>
          <p>
            {storyText(t, 'next', n)} {n.source ? src(n.source) : null}
          </p>
        </li>
      ))}
    </ul>
  );
}

/**
 * The project story (contract 2.6): the backend's 8 sections, gated by evidence, with this page's widgets under them
 * (mode, places, progress, timeline, cost trail and lineage). Where the gate leaves a section empty, the registry's
 * own answer (NHAI's dates, the seed's tender floor) stands in before "No public record found yet".
 */
export function ProjectStory({p, t, src}: {p: ProjectView; t: T; src: (id: string | null | undefined) => React.ReactNode}) {
  if (!p.story?.length) return <StoryCard p={p} t={t} src={src} />;
  const sched = p.dates.scheduled_completion?.date;
  let ready: React.ReactNode = null;
  if (p.ready.kind === 'floor' && p.ready.date) ready = t('project.ready.floor', {date: date(t, p.ready.date)});
  let late: React.ReactNode;
  if (p.late) late = <span className="late">{t('project.late_answer.late', {duration: duration(t, p.late.since, p.late.as_of, 'obl'), date: date(t, p.late.since)})}</span>;
  else if (p.status === 'uc_on_time' && sched) late = t('project.late_answer.on_time', {left: duration(t, p.as_of, sched, 'long'), date: date(t, sched)});
  else if (p.status === 'approved' || p.status === 'awarded') late = t('project.late_answer.not_started');
  else if (p.status === 'completed' || p.status === 'open_pending') late = t('project.late_answer.done');
  else late = null;
  const cost = p.cost;
  const verdict =
    cost.trail.length < 2
      ? null
      : cost.comparable && cost.overrun_inr !== null
        ? t('project.cost_compare_ok', {delta: money(t, Math.abs(cost.overrun_inr)), pct: (cost.overrun_pct ?? 0).toFixed(1) + '%'}) + (cost.compare?.note ? ' ' + cost.compare.note : '')
        : t('project.cost_compare_not');
  const lineage = p.costs_log && p.costs_log.rows.filter((r) => r.firm).length > 1 && !p.rich ? <CostLineage log={p.costs_log} t={t} showNote={!p.story.find((x) => x.key === 'cost')?.lines.some((l) => l.note)} /> : null;
  const chain = p.crumbs ?? [];
  const corridor = chain[chain.length - 1];
  const corridorName = !corridor ? null : corridor.page !== false ? (
    <Link prefetch={false} href={corridorHref(corridor.slug)}>
      {corridor.name}
    </Link>
  ) : (
    corridor.name
  );
  const registryHappened = p.rich ? p.happened : p.happened.filter((h) => h.key !== 'first_seen');
  return (
    <StorySections
      sections={p.story}
      t={t}
      fallback={{
        when_ready: ready ? <p className="answer">{ready} {src(p.ready.source)}</p> : undefined,
        late: late ? <p className="answer">{late}</p> : undefined,
        happened: registryHappened.length ? <HappenedList items={registryHappened} t={t} src={src} /> : undefined,
        next: p.rich ? <NextList items={p.next} t={t} src={src} /> : undefined,
      }}
      extras={{
        what: (
          <>
            <p className="sub">
              <ModeText p={p} t={t} /> {src(p.mode.source)}
              {p.mode_conflict ? <> {t('project.mode_conflict', {nhai: p.mode_conflict.raw ?? ''})} {src(p.mode_conflict.source)}</> : null}
            </p>
            {p.field && t.has('project.field.' + p.field) ? <p className="sub">{t('project.field.' + p.field)}</p> : null}
            {p.contractor ? <p className="sub">{t('project.contractor', {name: p.contractor})}</p> : null}
            {p.unit ? <p className="sub">{t.msg(p.unit)}</p> : null}
            {corridor && p.pkg ? (
              <p className="sub">
                {p.pkg.of
                  ? rich(t, p.pkg.label ? 'project.package_of' : 'project.package_of_nolabel', {name: corridorName}, {pkg: p.pkg.label ?? '', n: p.pkg.of})
                  : corridorName}
              </p>
            ) : null}
          </>
        ),
        where: (
          <>
            {p.districts.length || p.constituencies.length ? (
              <dl>
                {p.districts.length ? (
                  <>
                    <dt>{t('project.districts')}</dt>
                    <dd className="place-links">
                      {p.districts.map((d) => (
                        <Link prefetch={false} key={d} href={placeHref('district', d)} title={t('project.see_place', {place: d})}>
                          {d}
                        </Link>
                      ))}
                    </dd>
                  </>
                ) : null}
                {p.constituencies.length ? (
                  <>
                    <dt>{t('project.constituencies')}</dt>
                    <dd className="place-links">
                      {p.constituencies.map((c) => (
                        <Link prefetch={false} key={c} href={placeHref('pc', c)} title={t('project.see_place', {place: c})}>
                          {c}
                        </Link>
                      ))}
                    </dd>
                  </>
                ) : null}
              </dl>
            ) : null}
            {p.approx?.note ? (
              <p className="sub approx-note">
                <Info />
                {t.msg(p.approx.note)}
              </p>
            ) : null}
          </>
        ),
        status: (
          <>
            <div>
              <StatusChip s={p.status} t={t} big />
            </div>
            {p.progress?.physical_pct !== null && p.progress?.physical_pct !== undefined && showsProgress(p.status, p.lead?.kind) ? (
              <div className="progress-big">
                <ProgressBar pct={p.progress.physical_pct} s={p.status} label={t('a11y.progress', {pct: p.progress.physical_pct.toFixed(0)})} />
                <div className="lbl">
                  <span>{p.state_agency ? t('project.progress_dated', {pct: p.progress.physical_pct.toFixed(p.progress.physical_pct % 1 ? 1 : 0), date: date(t, p.progress.as_of)}) : t('project.progress', {pct: p.progress.physical_pct.toFixed(p.progress.physical_pct % 1 ? 1 : 0)})}</span>
                  {p.progress.financial_pct !== null ? <span>{t('project.progress_financial', {pct: p.progress.financial_pct.toFixed(0)})}</span> : null}
                </div>
              </div>
            ) : null}
            {p.status === 'open_pending' ? (
              <p className="sub">
                <Term k="PCC" />
              </p>
            ) : null}
          </>
        ),
        when_ready: p.dates.appointed ? (
          <p className="sub">
            {t('timeline.appointed')}: {date(t, p.dates.appointed.date)} (<Term k="APPOINTED" />)
          </p>
        ) : null,
        late: (
          <>
            {p.slip && p.slip.extensions > 0 ? (
              <p className="sub">
                {t('project.late_answer.slip', {n: p.slip.extensions, span: daySpan(t, p.slip.days)})} <Term k="CORRIGENDUM" />
              </p>
            ) : null}
            <Timeline items={p.timeline} late={p.late} asOf={p.as_of} />
          </>
        ),
        cost: (
          <>
            {cost.headline && cost.headline.key !== 'sanctioned' && p.agency === 'NHAI' ? (
              <p className="sub">
                <Term k="TCC" />
              </p>
            ) : null}
            {cost.per_km_inr ? <p className="sub">{t('project.per_km', {amount: money(t, cost.per_km_inr)})}</p> : null}
            {cost.trail.length > 1 ? <CostTrail trail={cost.trail} sources={p.sources} /> : null}
            {verdict ? <p className="ct-verdict">{verdict}</p> : null}
            {lineage}
          </>
        ),
        happened: p.story.find((s) => s.key === 'happened')?.lines.length && registryHappened.length ? <HappenedList items={registryHappened} t={t} src={src} /> : null,
        next: p.rich && p.story.find((s) => s.key === 'next')?.lines.length ? <NextList items={p.next} t={t} src={src} /> : null,
      }}
    />
  );
}

export function Flags({p, t, src}: {p: ProjectView; t: T; src: (id: string | null | undefined) => React.ReactNode}) {
  if (!p.flags.length) return null;
  return (
    <section className="sec" aria-labelledby="s-flags">
      <h2 id="s-flags">{t('project.flags')}</h2>
      <ul className="flags">
        {p.flags.map((f, i) => (
          <li key={i}>
            {f.key.startsWith('location') || f.key === 'awards_hidden' || f.key === 'nhai_stage_list_old' || f.key === 'note' ? <Info /> : <Alert />}
            <p>
              {f.msg ? t.msg(f.msg) : t('flags.' + f.key, fmtParams(t, f.params))} {f.source ? src(f.source) : null}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
