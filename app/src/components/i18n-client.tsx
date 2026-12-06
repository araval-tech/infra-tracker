'use client';
// The language of the client components on a page. English is in the bundle; another language's files (its UI
// strings and the backend's strings, src/generated/i18n-loaders.ts) load once, as their own chunk, on that language's
// pages only. While they load during hydration the server's HTML (already in that language) stays as it is: the
// provider suspends inside its own boundary, so React hydrates the page once the strings are there.
import {Suspense, use, useContext} from 'react';
import {getT, isRegistered, registerLocale, type Locale, type T} from '@/i18n';
import {LOADERS} from '@/generated/i18n-loaders';
import {LocaleCtx} from './i18n-context';

const Ctx = LocaleCtx!;

type Thenable = Promise<T> & {status?: 'fulfilled'; value?: T};
const pending = new Map<Locale, Thenable>();
/** A language's files, once per page: resolves to its `t` (English when the build lacks the language). */
export function loadLocale(locale: Locale): Thenable {
  let p = pending.get(locale);
  if (p) return p;
  const load = LOADERS[locale];
  p = (locale === 'en' || isRegistered(locale) || !load
    ? Promise.resolve(getT(locale))
    : load().then((f) => {
        registerLocale(locale, f.ui, f.be, f.beEn, f.pages, f.places ? {places: f.places} : null);
        return getT(locale);
      })) as Thenable;
  // React's use() returns a settled promise synchronously once it knows it settled
  p.then((v) => {
    p!.status = 'fulfilled';
    p!.value = v;
  });
  pending.set(locale, p);
  return p;
}

function Loaded({locale, children}: {locale: Locale; children: React.ReactNode}) {
  const t = use(loadLocale(locale) as Promise<T>);
  return <Ctx.Provider value={t}>{children}</Ctx.Provider>;
}

export function LocaleProvider({locale, children}: {locale: Locale; children: React.ReactNode}) {
  if (locale === 'en') return <Ctx.Provider value={getT('en')}>{children}</Ctx.Provider>;
  // always the same tree for a language, on the server and in the browser, loaded or not (hydration must match)
  return (
    <Suspense fallback={null}>
      <Loaded locale={locale}>{children}</Loaded>
    </Suspense>
  );
}

export function useT(): T {
  return useContext(Ctx);
}
