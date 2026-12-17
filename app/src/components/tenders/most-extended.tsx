// The tenders whose bid deadline moved most often (server-rendered, no JS): home teaser and the tenders page.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {date, num, daySpan} from '@/i18n';
import {projectLink} from './project-link';
import {tenderTitle, type TitlePlain} from './title';
import {OfficialLine} from './official-line';
import {AggLine, aggClosed} from './aggregator';
import type {Aggregator} from '@/lib/model-extra';

type Row = {id: string; portal: string; state: string | null; org: string; title: string; tp?: TitlePlain | null; sector: string; ext: number; slip: number; due0: string; due: string; project: string | null; /** contract 2.45 */ agg?: Aggregator | null};

const clipTo = (s: string, n?: number) => (n && s.length > n ? s.slice(0, n - 1).replace(/[\s,(-]+\S*$/, '') + '…' : s);

/** `clip`: shorten long tender titles (the home teaser); the full title stays in the tooltip */
export function MostExtended({rows, t, asOf, limit, clip}: {rows: Row[]; t: T; asOf: string; limit?: number; clip?: number}) {
  return (
    <ol className="tn-list most">
      {rows.slice(0, limit ?? rows.length).map((r) => {
        const title = tenderTitle(t, r.title, r.tp);
        const tip = clip && title.length > clip ? title : null;
        return (
        <li key={r.id} className="tn" data-ext="true">
          <div className="tn-top">
            <span className="tag">{t('tenders.sector.' + r.sector)}</span>
            <span className="tn-moved is-moved">{t('tenders.pushed', {n: r.ext, span: daySpan(t, r.slip ?? 0)})}</span>
          </div>
          <h3 className="tn-title" title={tip || undefined}>
            {clipTo(title, clip)}
          </h3>
          <OfficialLine t={t} title={r.title} tp={r.tp} />
          <p className="tn-meta">
            <span lang="en">{r.org}</span>
            {r.state ? t('list.dot') + t.place(r.state) : ''}
          </p>
          <p className="tn-meta">
            {t('list.paren', {text: t('tenders.due', {date: date(t, r.due?.slice(0, 10))}), note: t('tenders.due_first', {date: date(t, r.due0?.slice(0, 10))})})}
            {r.due && r.due.slice(0, 10) < asOf ? t('list.dot') + (aggClosed(t, r.agg, r.due.slice(0, 10)) ?? t('tenders.bids_closed')) : ''}
            {r.project ? (
              <>
                {t('list.dot')}
                <Link prefetch={false} href={projectLink(r.project)}>
                  {t('tenders.linked_open')}
                </Link>
              </>
            ) : null}
          </p>
          {r.agg ? <AggLine a={r.agg} t={t} /> : null}
        </li>
        );
      })}
    </ol>
  );
}
