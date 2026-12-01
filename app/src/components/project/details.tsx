'use client';
// Collapsed analyst view. Its JSON is fetched only when someone opens it.
import {useState} from 'react';
import {useT} from '../i18n-client';
import {date, money, daySpan, type BeMsg} from '@/i18n';
import {asset} from '@/lib/paths';
import {Chevron} from '../icons';

type Tender = {
  tender_id: string;
  ref_no: string;
  title: string;
  kind_label: string;
  mode_label: string;
  published_at: string;
  original_closing: string;
  current_closing: string;
  extensions_count: number;
  days_slipped: number;
  tender_value_inr: number | null;
  corrigenda: {corr_no: number; description: string; published_at: string; old_due: string | null; new_due: string | null; delta_days: number | null}[];
};
type Ev = {date: string; date_kind: string; stage: string; title: string; /** the title's structure (contract 2.19) */ title_i18n?: BeMsg; source: string; source_url: string | null; confidence: number; extractor: string};
type Cost = {cost_kind: string; amount_inr: number; basis: string; as_of_date: string; source: string; source_url: string | null; scope_note: string | null; is_estimate: boolean};
type Src = {label: string; status: string; reason: string | null; last_success_at: string | null};
type Details = {
  id: string;
  as_of: string;
  nhai: {source: {label: string; url: string; layer: string | null; pulled_at: string}; fields: Record<string, unknown>};
  history: {at: string; field: string; old: unknown; new: unknown}[];
  rich: null | {tenders: Tender[]; events: Ev[]; costs: Cost[]; sources: Src[]; stages: {key: string; label: string; status: string; status_note: string | null}[]};
};

type Card = {
  contract_version: string;
  id: string;
  raw: Record<string, unknown> | null;
  source: {label: string; url: string; layer: string | null; snapshot_date: string};
  history: {snapshot_date: string; kind: string; text: string; changes: {field: string; label?: string; old: unknown; new: unknown; text?: string}[]}[];
  events: Ev[];
  linked_project: (NonNullable<Details['rich']> & {sources?: Src[]}) | null;
};
/** Contract 2.x project cards (backend) and the fixture details share one view. */
function normalize(raw: Details | Card): Details & {registryEvents?: Ev[]} {
  if (!('contract_version' in raw)) return raw;
  const c = raw;
  return {
    id: c.id,
    as_of: c.source?.snapshot_date,
    nhai: {source: {label: c.source?.label, url: c.source?.url, layer: c.source?.layer, pulled_at: c.source?.snapshot_date}, fields: c.raw ?? {}},
    history: (c.history ?? []).flatMap((h) =>
      h.changes?.length ? h.changes.map((ch) => ({at: h.snapshot_date, field: ch.label ?? ch.field, old: ch.old, new: ch.new})) : [{at: h.snapshot_date, field: h.kind, old: '', new: h.text}],
    ),
    rich: c.linked_project ? {...c.linked_project, sources: c.linked_project.sources ?? []} : null,
    registryEvents: c.events ?? [],
  };
}

/** `children`: shown at the top of the fold before anything loads (the page's sources list). */
export function DetailsPanel({path, asOf, children}: {path: string; asOf: string; children?: React.ReactNode}) {
  const t = useT();
  const [data, setData] = useState<(Details & {registryEvents?: Ev[]}) | null>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle');
  const load = () => {
    if (data || state === 'loading') return;
    setState('loading');
    fetch(asset(path))
      .then((r) => {
        if (!r.ok) throw new Error(String(r.status));
        return r.json();
      })
      .then((d: Details | Card) => {
        const n = normalize(d);
        // the served card leaves out the day's snapshot stamp (scripts/stable-cards.mjs): the page's own date
        setData({...n, as_of: n.as_of ?? asOf, nhai: {...n.nhai, source: {...n.nhai.source, pulled_at: n.nhai.source.pulled_at ?? asOf}}});
        setState('idle');
      })
      .catch(() => setState('error'));
  };
  const d = (s: string | null | undefined) => (s ? date(t, s.slice(0, 10)) : '—');
  return (
    <details className="details" onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && load()}>
      <summary>
        <h2>{t('project.details')}</h2>
        <p>{t('project.details_hint')}</p>
        <Chevron />
      </summary>
      <div className="details-body">
        {children ? <div className="details-sources">{children}</div> : null}
        {state === 'loading' ? <p role="status">{t('project.loading_details')}</p> : null}
        {state === 'error' ? <p role="alert">{t('project.details_failed')}</p> : null}
        {data ? (
          <>
            <div>
              <h3>{t('project.raw_fields')}</h3>
              <p style={{fontSize: 14, color: 'var(--muted)', marginBottom: 8}}>
                <a href={data.nhai.source.url} target="_blank" rel="noopener noreferrer">
                  {data.nhai.source.label}
                  {data.nhai.source.layer ? ` (${data.nhai.source.layer})` : ''}
                </a>
                {t('list.dot')}{t('project.as_of', {date: d(data.nhai.source.pulled_at)})}
              </p>
              <div className="tbl-wrap">
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>{t('project.field')}</th>
                      <th>{t('project.value')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(data.nhai.fields).map(([k, v]) => (
                      <tr key={k}>
                        <td className="k">{k}</td>
                        <td>{v === null || v === '' ? '—' : String(v)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            <div>
              <h3>{t('project.history')}</h3>
              {data.history.length ? (
                <div className="tbl-wrap">
                  <table className="tbl">
                    <tbody>
                      {data.history.map((h, i) => (
                        <tr key={i}>
                          <td>{d(h.at)}</td>
                          <td className="k">{h.field}</td>
                          <td>
                            {String(h.old)} → {String(h.new)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p style={{color: 'var(--ink-2)'}}>{t('project.history_none', {date: d(asOf)})}</p>
              )}
            </div>
            {data.registryEvents?.length ? (
              <div>
                <h3>{t('project.events')}</h3>
                <div className="tbl-wrap">
                  <table className="tbl">
                    <tbody>
                      {data.registryEvents.map((e, i) => (
                        <tr key={i}>
                          <td style={{whiteSpace: 'nowrap'}}>{e.date ? e.date.slice(0, 10) : '—'}</td>
                          <td>{e.date_kind}</td>
                          <td>{t.msg(e.title_i18n ?? e.title)}</td>
                          <td>{e.source}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}
            {data.rich ? (
              <>
                <div>
                  <h3>{t('project.tenders')}</h3>
                  {data.rich.tenders.map((tn) => (
                    <div key={tn.tender_id} style={{marginBottom: 14}}>
                      <p style={{fontWeight: 600}}>
                        {tn.tender_id} · {tn.kind_label} · {tn.mode_label}
                      </p>
                      <p style={{fontSize: 14.5, color: 'var(--ink-2)', margin: '4px 0 8px'}}>{tn.title}</p>
                      <p style={{fontSize: 14.5}}>
                        {t('project.tender_row', {kind: tn.kind_label, published: d(tn.published_at), due: d(tn.current_closing), first: d(tn.original_closing)})}{' '}
                        {t('project.extensions_n', {n: tn.extensions_count})}
                        {tn.tender_value_inr ? t('list.dot') + money(t, tn.tender_value_inr) : ''}
                      </p>
                      {tn.corrigenda.length ? (
                        <div className="tbl-wrap" style={{marginTop: 8}}>
                          <table className="tbl">
                            <tbody>
                              {tn.corrigenda.map((c) => (
                                <tr key={c.corr_no}>
                                  <td>{d(c.published_at)}</td>
                                  <td>{c.description}</td>
                                  <td>
                                    {c.old_due && c.new_due
                                      ? t('project.corr', {n: c.corr_no, old: d(c.old_due), new: d(c.new_due), days: c.delta_days ?? '', span: daySpan(t, c.delta_days ?? 0, 'obl')})
                                      : '—'}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
                <div>
                  <h3>{t('project.events')}</h3>
                  <div className="tbl-wrap">
                    <table className="tbl">
                      <tbody>
                        {data.rich.events.map((e, i) => (
                          <tr key={i}>
                            <td style={{whiteSpace: 'nowrap'}}>{e.date ? e.date.slice(0, 10) : '—'}</td>
                            <td>{e.date_kind}</td>
                            <td>{e.stage}</td>
                            <td>
                              {e.source_url ? (
                                <a href={e.source_url} target="_blank" rel="noopener noreferrer">
                                  {e.title}
                                </a>
                              ) : (
                                e.title
                              )}
                            </td>
                            <td>{e.source}</td>
                            <td>{e.confidence?.toFixed?.(2)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
                <div>
                  <h3>{t('project.costs_all')}</h3>
                  <div className="tbl-wrap">
                    <table className="tbl">
                      <tbody>
                        {data.rich.costs.map((c, i) => (
                          <tr key={i}>
                            <td style={{whiteSpace: 'nowrap'}}>{c.as_of_date}</td>
                            <td>{c.cost_kind}</td>
                            <td style={{whiteSpace: 'nowrap'}}>{money(t, c.amount_inr)}</td>
                            <td>{c.basis}</td>
                            <td>{c.scope_note ?? ''}</td>
                            <td>
                              {c.source_url ? (
                                <a href={c.source_url} target="_blank" rel="noopener noreferrer">
                                  {c.source}
                                </a>
                              ) : (
                                c.source
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
                <div hidden={!data.rich.sources?.length}>
                  <h3>{t('project.sources_all')}</h3>
                  <div className="tbl-wrap">
                    <table className="tbl">
                      <tbody>
                        {(data.rich.sources ?? []).map((s, i) => (
                          <tr key={i}>
                            <td>{s.label}</td>
                            <td>{s.status}</td>
                            <td>{s.reason ?? ''}</td>
                            <td>{d(s.last_success_at)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            ) : null}
          </>
        ) : null}
      </div>
    </details>
  );
}
