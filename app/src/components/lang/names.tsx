'use client';
// Names of data a page's client components show (data contract 2.36), handed to the browser by the page: the browser
// holds only a language's places (src/generated/i18n-loaders.ts), not its thousands of project names. The page
// (a server component) picks the few it shows (namesFor in '@/i18n') and wraps the client part in <WithNames>; they are
// added before the children render, on the server's render and in the browser alike, so both print the same.
import {addNames, type DataNames, type Locale} from '@/i18n';

export function WithNames({locale, names, children}: {locale: Locale; names: DataNames | null; children: React.ReactNode}) {
  if (names) addNames(locale, names);
  return <>{children}</>;
}
