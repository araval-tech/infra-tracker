'use client';
// The language a long-tail page is shown in, when the reader picked one in place (components/lang/long-tail.tsx).
import {useEffect, useState} from 'react';
import type {Locale} from '@/i18n';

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
