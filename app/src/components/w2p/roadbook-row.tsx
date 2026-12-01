'use client';
// A roadbook row: hovering or focusing it lights its line on the map; its pin button frames the line (and brings the
// map into view on phones). Rows without a drawn line have no pin.
import {useT} from '../i18n-client';
import {Pin} from '../icons';
import {roadbookHover, roadbookShow} from './corridor-live';

export function RbRow({id, className, drawn, name, s, children}: {id: string; className?: string; drawn: boolean; name: string; s: string; children: React.ReactNode}) {
  const t = useT();
  return (
    <li className={'w2-rb-row' + (className ? ' ' + className : '')} data-s={s} data-drawn={drawn ? 'true' : 'false'} onMouseEnter={() => drawn && roadbookHover(id)} onMouseLeave={() => roadbookHover(null)} onFocus={() => drawn && roadbookHover(id)} onBlur={() => roadbookHover(null)}>
      {children}
      {drawn ? (
        <button type="button" className="w2-rb-pin" onClick={() => roadbookShow(id)} aria-label={t('w2p.rb.show', {name})} title={t('w2p.rb.show', {name})}>
          <Pin />
        </button>
      ) : null}
    </li>
  );
}
