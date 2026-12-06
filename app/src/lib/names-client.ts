// The browser's copy of a language's names of data (data contract 2.36): d/names-<lang>.json, every place and
// project / line / corridor name of the export in that language (scripts/prepare-i18n.mjs). Loaded on first need, on
// that language's pages only, by the client parts that list or find things the page did not render on the server
// (the search, the rail / metro / road lists, the map's cards); English pages never load it.
import {addNames, type Locale} from '@/i18n';
import {asset} from '@/lib/paths';

const loads = new Map<Locale, Promise<boolean>>();

/** Resolves true once the language's names are known to its `t` (false: none for this build or the fetch failed;
 *  the names then stay in English). */
export function loadNames(locale: Locale): Promise<boolean> {
  if (locale === 'en') return Promise.resolve(false);
  let p = loads.get(locale);
  if (!p) {
    p = fetch(asset(`d/names-${locale}.json`))
      .then((r) => (r.ok ? (r.json() as Promise<{places?: Record<string, string>; names?: Record<string, string>}>) : null))
      .then((d) => {
        if (!d) return false;
        addNames(locale, d);
        return true;
      })
      .catch(() => {
        loads.delete(locale);
        return false;
      });
    loads.set(locale, p);
  }
  return p;
}
