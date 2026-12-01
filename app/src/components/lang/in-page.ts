'use client';
// The language a page without copies per language is shown in, when the reader picked one in place
// (components/lang/long-tail.tsx).
import {useEffect, useState} from 'react';
import type {Locale} from '@/i18n';

/** The pages the in-page language choice re-renders (IN_PAGE in src/i18n/index.ts), by their body (src/views/):
 *  highway projects, rail projects, state and city roads, a builder, the builders' hub. */
export type InPageKind = 'p' | 'r' | 's' | 'builder' | 'builders';

export const LANG_EVENT = 'kch:lang';
/** fired by the long-tail page once it shows a language */
export const LANG_SHOWN = 'kch:lang-shown';

let shown: Locale | null = null;
export function setShown(l: Locale) {
  shown = l;
  window.dispatchEvent(new CustomEvent(LANG_SHOWN, {detail: l}));
}

/** null on a page without an in-place language choice */
export function useInPageLocale(): Locale | null {
  const [l, setL] = useState<Locale | null>(null);
  useEffect(() => {
    setL(shown);
    const on = (e: Event) => setL((e as CustomEvent<Locale>).detail);
    window.addEventListener(LANG_SHOWN, on);
    return () => window.removeEventListener(LANG_SHOWN, on);
  }, []);
  return l;
}
