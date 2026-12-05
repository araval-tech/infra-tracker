'use client';
// The language switcher in the site header: the build's languages in their own scripts. A link keeps the reader on
// this page in that language when the language has it (else that language's hub; the entry says so). On a long-tail
// page (projects, rail projects, state and city roads: not copied per language) the entries re-render the page in
// place (components/lang/long-tail.tsx listens for `kch:lang`). A link to the same page keeps the page's own query
// (the tender page's ?id=, a list's filters), read when the menu opens. Language names use the system font
// (src/app/indic.css), so an English page never downloads an Indic font for them.
import {useEffect, useRef, useState} from 'react';
import {useT} from '../i18n-client';
import type {Locale} from '@/i18n';
import {withBase} from '../link';
import {LANG_EVENT, useInPageLocale} from './in-page';

export type MenuItem = {locale: Locale; name: string; tag: string; href: string | null; exact: boolean};

export function LangMenu({items}: {items: MenuItem[]}) {
  const t = useT();
  const box = useRef<HTMLDetailsElement>(null);
  const inPage = useInPageLocale();
  const current = items.find((x) => x.locale === (inPage ?? t.locale)) ?? items[0];
  const [open, setOpen] = useState(false);
  // the address's query as it is when the menu opens, for the links to this same page (never ?lang=: that is the
  // in-page choice, which a page of the language's own does not need)
  const [query, setQuery] = useState('');
  const toggle = (now: boolean) => {
    if (now) {
      const q = new URLSearchParams(window.location.search);
      q.delete('lang');
      const s = q.toString();
      setQuery(s ? '?' + s : '');
    }
    setOpen(now);
  };
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !box.current?.contains(e.target as Node)) {
        setOpen(false);
        if (e instanceof KeyboardEvent) box.current?.querySelector('summary')?.focus();
      }
    };
    document.addEventListener('keydown', close);
    document.addEventListener('pointerdown', close);
    return () => {
      document.removeEventListener('keydown', close);
      document.removeEventListener('pointerdown', close);
    };
  }, [open]);
  if (items.length < 2) return null;
  return (
    <details ref={box} className="lang-pick" open={open} onToggle={(e) => toggle((e.currentTarget as HTMLDetailsElement).open)} data-slot="lang-pick">
      <summary className="head-link lang-btn" aria-label={t('i18n.switch_current', {name: current.name})} title={t('i18n.switch_label')}>
        <svg viewBox="0 0 24 24" aria-hidden="true" className="lang-icon">
          <path d="M3 5h9M7.5 3v2M5 5c.5 3 2.6 5.7 5.5 7M10 5c-.6 3.4-3 6.4-6.5 8" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
          <path d="M12.5 21l4-10 4 10M14 17.5h5" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span lang={current.tag} className="lang-cur">
          {current.name}
        </span>
      </summary>
      <ul className="lang-list" role="list">
        {items.map((x) => {
          const here = x.locale === current.locale;
          const label = (
            <>
              <span lang={x.tag}>{x.name}</span>
              {!x.exact && !here ? <span className="lang-note">{t('i18n.not_here', {name: x.name})}</span> : null}
            </>
          );
          return (
            <li key={x.locale}>
              {x.href === null ? (
                <button
                  type="button"
                  className="lang-item"
                  aria-current={here ? 'true' : undefined}
                  onClick={() => {
                    setOpen(false);
                    window.dispatchEvent(new CustomEvent(LANG_EVENT, {detail: x.locale}));
                  }}
                >
                  {label}
                </button>
              ) : (
                <a className="lang-item" href={withBase(x.href) + (x.exact ? query : '')} hrefLang={x.tag} aria-current={here ? 'page' : undefined} title={x.exact ? undefined : t('i18n.not_here', {name: x.name})}>
                  {label}
                </a>
              )}
            </li>
          );
        })}
      </ul>
    </details>
  );
}
