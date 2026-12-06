'use client';
// The in-page language choice of a page that has no copy per language: a highway project, a rail project, a state or
// city road (about 5,500 pages, too many to copy per language within the file budget), a builder and the builders'
// hub (English-only pages, docs/i18n/site.md). The page arrives in English as always; when the reader picks a language
// in the header (or arrives with ?lang=hi, as links from a translated page carry), this loads the language's strings
// and the page body's code once, and renders the body again in that language from the same data (`model`, the page's
// build-time data). The document follows: <html lang> and dir, and the title the language's own copy of the page
// would have (`titles`, made at build time by lib/seo.ts inPageTitles); back to English restores them. The address
// and the canonical stay English; ?lang= is kept in the address bar so a shared link opens in the same language.
import {useCallback, useEffect, useRef, useState, useTransition} from 'react';
import {LOCALES, LOCALE_INFO, isLocale, addNames, type DataNames, type Locale, type T} from '@/i18n';
import {BODIES} from '@/generated/i18n-loaders';
import {LocaleProvider, loadLocale} from '../i18n-client';
import {LANG_EVENT, setShown, type InPageKind} from './in-page';
import '@/app/indic.css';

type Body = React.ComponentType<{m: never; t: T}>;
type View = {locale: Locale; Body: Body; t: T};
type Doc = {title: string; lang: string; dir: string};

export function LongTail({kind, model, titles, names, children}: {kind: InPageKind; model: unknown; /** the page's <title> in each other language of the build */ titles?: Partial<Record<Locale, string>>; /** the names of data the page shows, in each other language (contract 2.36, lib/seo.ts inPageNames) */ names?: Partial<Record<Locale, DataNames>>; children: React.ReactNode}) {
  const [view, setView] = useState<View | null>(null);
  const [, start] = useTransition();
  // the English document's title, lang and dir while another language is shown
  const english = useRef<Doc | null>(null);
  // Next renders the page's <title> itself and can write it again after this has set the language's (its metadata
  // hydrating after a page opened with ?lang=): while a language is shown, its title is put back
  const keep = useRef<MutationObserver | null>(null);

  const setDoc = useCallback(
    (l: Locale) => {
      const html = document.documentElement;
      keep.current?.disconnect();
      keep.current = null;
      if (l === 'en') {
        const d = english.current;
        if (!d) return;
        document.title = d.title;
        html.lang = d.lang;
        html.dir = d.dir;
        english.current = null;
        return;
      }
      english.current ??= {title: document.title, lang: html.lang, dir: html.dir};
      html.lang = LOCALE_INFO[l].tag;
      html.dir = LOCALE_INFO[l].dir;
      const title = titles?.[l] ?? english.current.title;
      document.title = title;
      keep.current = new MutationObserver(() => {
        if (document.title !== title) document.title = title;
      });
      keep.current.observe(document.head, {subtree: true, childList: true, characterData: true});
    },
    [titles],
  );
  useEffect(() => () => keep.current?.disconnect(), []);

  const choose = useCallback(
    async (l: Locale) => {
      const url = new URL(window.location.href);
      if (l === 'en' || !LOCALES.includes(l) || !BODIES[kind]) {
        start(() => setView(null));
        url.searchParams.delete('lang');
        window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
        setDoc('en');
        setShown('en');
        return;
      }
      try {
        const [mod, t] = await Promise.all([BODIES[kind]!() as Promise<{default: Body}>, loadLocale(l)]);
        addNames(l, names?.[l]);
        start(() => setView({locale: l, Body: mod.default, t}));
        url.searchParams.set('lang', l);
        window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
        setDoc(l);
        setShown(l);
      } catch {
        // the chunk did not load (offline): the page stays in English
      }
    },
    [kind, setDoc, names],
  );

  useEffect(() => {
    const want = new URLSearchParams(window.location.search).get('lang');
    if (isLocale(want) && want !== 'en') void choose(want);
    const on = (e: Event) => {
      const l = (e as CustomEvent<string>).detail;
      if (isLocale(l)) void choose(l);
    };
    window.addEventListener(LANG_EVENT, on);
    return () => window.removeEventListener(LANG_EVENT, on);
  }, [choose]);

  if (!view) return <>{children}</>;
  const {Body, t, locale} = view;
  return (
    <div lang={LOCALE_INFO[locale].tag} className="lt-body" data-lt={locale}>
      <LocaleProvider locale={locale}>
        <Body m={model as never} t={t} />
      </LocaleProvider>
    </div>
  );
}
