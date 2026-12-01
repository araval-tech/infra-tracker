// The routes of the other languages (app/[lang]/**/page.l10n.tsx) are the English pages (app/(en)/…) rendered with
// the language's strings. This makes one: its static params are the pages the language has (scripts/prepare-i18n.mjs
// chose them within the file budget), and anything else is a 404. A route type a language has no page of gets one
// placeholder ("_none", `output: export` needs a path) that is a 404, which scripts/postbuild.mjs removes.
import {notFound} from 'next/navigation';
import type {Metadata} from 'next';
import {translatedPages, hasTranslation, isLocale} from './server';

type Params = Record<string, string>;
type Props = {params: Promise<Params>};

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyPage = (p: any) => unknown;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyMeta = (p: any) => Promise<Metadata> | Metadata;

/** `exclude`: values of `key` that a static route next to this one serves (/highways/state-roads/ beside
 *  /highways/[slug]/). */
export function l10n({page, meta, path, prefix, key, exclude = []}: {page: AnyPage; meta?: AnyMeta; path: (p: Params) => string; prefix?: string; key?: string; exclude?: string[]}) {
  const has = (p: Params) => isLocale(p.lang) && hasTranslation(p.lang, path(p));
  return {
    params: ({params}: {params: {lang: string}}) => {
      if (!prefix || !key) return [{}];
      const re = new RegExp('^' + prefix.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '([^/]+)/$');
      const out = translatedPages(params.lang as never)
        .map((x) => re.exec(x)?.[1])
        .filter((x): x is string => !!x && !exclude.includes(x))
        .map((v) => ({[key]: v}));
      return out.length ? out : [{[key]: '_none'}];
    },
    metadata: async (props: Props): Promise<Metadata> => {
      const p = await props.params;
      if (!has(p)) return {};
      return meta ? meta(props) : {};
    },
    Page: async (props: Props) => {
      const p = await props.params;
      if (!has(p)) notFound();
      return page(props) as React.ReactNode;
    },
  };
}
