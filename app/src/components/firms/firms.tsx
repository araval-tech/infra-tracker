// Pieces the agency and builder pages share (styles: ./firms.css; the charts: ./viz.tsx). Server components, no hooks.
import './firms.css';
import Link from '@/components/link';
import type {T} from '@/i18n';
import {dots} from '@/i18n';
import {titleOf} from '@/lib/titles';
import type {PageLink} from '@/lib/firms-data';

/** A linked record's name as the lists show it; the record's own text when it has no page here. */
export const linkTitle = (t: T, l: PageLink, fallback: string | null) => (l?.t ? titleOf(t, l.t, l.tk ?? null) : fallback ?? '');

/** One record in a plain list: its page's link and a short meta line. */
export function RecordRow({t, link, name, meta, late}: {t: T; link: PageLink; name: string; meta: (string | null | false)[]; late?: boolean}) {
  const body = (
    <>
      <span className="b-name">{name}</span>
      {meta.some(Boolean) ? (
        <span className="b-meta">
          <span className={late ? 'is-late' : undefined}>{dots(t, meta)}</span>
        </span>
      ) : null}
    </>
  );
  return (
    <li>
      {link ? (
        <Link prefetch={false} className="b-row" href={link.href}>
          {body}
        </Link>
      ) : (
        <div className="b-row fb-plain">{body}</div>
      )}
    </li>
  );
}
