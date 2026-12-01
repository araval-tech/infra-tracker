// Every in-site link is a plain anchor: a page is one HTML file and the browser loads it whole. The site ships no
// per-page navigation payloads (Next's index.txt), which kept the export thousands of files nearer Cloudflare Pages'
// 20,000-file limit; the browser's own back/forward cache and scroll restoration do the rest.
//
// On a page in another language a site path becomes that language's page when the build has one ("/c/x/" ->
// "/hi/c/x/"; t.href in src/i18n): in a server component from the page's language (lib/request-locale), in a client
// component from the LocaleProvider. English pages get the path exactly as written.
import * as React from 'react';
import type {AnchorHTMLAttributes, ReactNode} from 'react';
import {BASE} from '@/lib/paths';
import {getT, MULTI, type T} from '@/i18n';
import {requestLocale} from '@/lib/request-locale';
import {LocaleCtx} from './i18n-context';

type Props = Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href'> & {href: string; /** accepted for call-site compatibility; nothing is prefetched */ prefetch?: boolean; children?: ReactNode};

/** A site path ("/p/x/") gets the base path; anything else (a full URL, "#anchor", "mailto:") is left alone. */
export const withBase = (href: string) => (href.startsWith('/') && !href.startsWith('//') ? BASE + href : href);

// hooks exist in the browser and in server rendering of client components, not in server components (react-server)
const useCtx = (React as unknown as Record<string, unknown>)['use' + 'Context'] as undefined | ((c: React.Context<T>) => T);

export default function Link({href, prefetch: _prefetch, children, ...rest}: Props) {
  let to = href;
  if (MULTI) {
    const t = typeof useCtx === 'function' && LocaleCtx ? useCtx(LocaleCtx) : getT(requestLocale());
    to = t.href(href);
  }
  return (
    <a href={withBase(to)} {...rest}>
      {children}
    </a>
  );
}
