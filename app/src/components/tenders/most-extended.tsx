// The tenders whose bid deadline moved most often (server-rendered, no JS): home teaser and the tenders page.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {date, num, daySpan} from '@/i18n';
import {projectLink} from './project-link';

type Row = {id: string; portal: string; state: string | null; org: string; title: string; sector: string; ext: number; slip: number; due0: string; due: string; project: string | null};

const clipTo = (s: string, n?: number) => (n && s.length > n ? s.slice(0, n - 1).replace(/[\s,(-]+\S*$/, '') + '…' : s);

/** `clip`: shorten long tender titles (the home teaser); the full title stays in the tooltip */
export function MostExtended({rows, t, asOf, limit, clip}: {rows: Row[]; t: T; asOf: string; limit?: number; clip?: number}) {
  return (
    <ol className="tn-list most">
      {rows.slice(0, limit ?? rows.length).map((r) => (
        <li key={r.id} className="tn" data-ext="true">
          <div className="tn-top">
            <span className="tag">{t('tenders.sector.' + r.sector)}</span>
            <span className="tn-moved is-moved">{t('tenders.pushed', {n: r.ext, span: daySpan(t, r.slip ?? 0)})}</span>
          </div>
          <h3 className="tn-title" title={clip && r.title.length > clip ? r.title : undefined}>
            {clipTo(r.title, clip)}
          </h3>
          <p className="tn-meta">
            {r.org}
            {r.state ? t('list.dot') + r.state : ''}
          </p>
          <p className="tn-meta">
            {t('list.paren', {text: t('tenders.due', {date: date(t, r.due?.slice(0, 10))}), note: t('tenders.due_first', {date: date(t, r.due0?.slice(0, 10))})})}
            {r.due && r.due.slice(0, 10) < asOf ? t('list.dot') + t('tenders.closed') : ''}
            {r.project ? (
              <>
                {t('list.dot')}
                <Link prefetch={false} href={projectLink(r.project)}>
                  {t('tenders.linked_open')}
                </Link>
              </>
            ) : null}
          </p>
        </li>
      ))}
    </ol>
  );
}
