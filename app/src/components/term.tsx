'use client';
import {useId} from 'react';
import {useT} from './i18n-client';
import {Close} from './icons';
import {withBase} from './link';
import {glossaryHref} from '@/lib/paths';

/** A glossary word: a native popover (light-dismiss, Esc, focus return) with a plain explanation. */
export function Term({k, children}: {k: string; children?: React.ReactNode}) {
  const t = useT();
  const id = 'g' + useId().replace(/[^a-zA-Z0-9]/g, '');
  const term = t(`glossary.${k}.term`);
  return (
    <>
      <button type="button" className="term" popoverTarget={id} aria-label={t('glossary.open', {term})}>
        {children ?? term}
      </button>
      {/* spans, not divs: a term can sit inside a paragraph */}
      <span id={id} popover="auto" className="gloss" role="dialog" aria-labelledby={id + 'h'}>
        <span className="gloss-h" id={id + 'h'}>
          {term}
        </span>
        <span className="gloss-b">{t(`glossary.${k}.body`)}</span>
        <a className="gloss-all" href={withBase(t.href(glossaryHref(k)))}>
          {t('glossary.all')}
        </a>
        <button type="button" className="icon-btn x" popoverTarget={id} popoverTargetAction="hide" aria-label={t('glossary.close')}>
          <Close />
        </button>
      </span>
    </>
  );
}
