'use client';
// The in-page language choice of a long-tail page (a highway project, a rail project, a state or city road: about
// 5,500 pages, too many to copy per language within the file budget). The page arrives in English as always; when the
// reader picks a language in the header (or arrives with ?lang=hi, as links from a translated page carry), this loads
// the language's strings and the page body's code once, and renders the body again in that language from the same
// data (`model`, the page's build-time data). The address and the canonical stay English; ?lang= is kept in the
// address bar so a shared link opens in the same language.
import {useCallback, useEffect, useState, useTransition} from 'react';
import {LOCALES, LOCALE_INFO, isLocale, type Locale, type T} from '@/i18n';
import {BODIES} from '@/generated/i18n-loaders';
import {LocaleProvider, loadLocale} from '../i18n-client';
import {LANG_EVENT, setShown} from './in-page';
import '@/app/indic.css';

type Body = React.ComponentType<{m: never; t: T}>;
type View = {locale: Locale; Body: Body; t: T};

export function LongTail({kind, model, children}: {kind: 'p' | 'r' | 's'; model: unknown; children: React.ReactNode}) {
  const [view, setView] = useState<View | null>(null);
  const [, start] = useTransition();

  const choose = useCallback(
    async (l: Locale) => {
      const url = new URL(window.location.href);
      if (l === 'en' || !LOCALES.includes(l) || !BODIES[kind]) {
        start(() => setView(null));
        url.searchParams.delete('lang');
        window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
        setShown('en');
        return;
      }
      try {
        const [mod, t] = await Promise.all([BODIES[kind]!() as Promise<{default: Body}>, loadLocale(l)]);
        start(() => setView({locale: l, Body: mod.default, t}));
        url.searchParams.set('lang', l);
        window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
        setShown(l);
      } catch {
        // the chunk did not load (offline): the page stays in English
      }
    },
    [kind],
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
