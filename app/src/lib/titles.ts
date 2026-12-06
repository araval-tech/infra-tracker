// A highway package's short title in the reader's language: "Delhi–Vadodara Expressway · Package 31". The build keeps
// its parts (scripts/prepare-views.mjs, humanTitle): the corridor's name (data) and NHAI's package word and number,
// which the page says with its own strings (pkgtitle.package, pkgtitle.section). Client-safe.
import {dots, type T} from '@/i18n';

export type TitleParts = {name: string; w: 'package' | 'section'; n: string};

/** The short title, or `title` as given when it has no parts (the official name, or a title from another source); in
 *  another language with its names in that language (`t.name`, data contract 2.36) where they have a translation. */
export const titleOf = (t: T, title: string, k?: TitleParts | null): string => (k ? dots(t, [t.named(k.name), t('pkgtitle.' + k.w, {n: k.n})]) : t.named(title));
/** The official English name to show beside titleOf's title: the official name itself when that is what titleOf
 *  translated, the corridor's when only it was; null on English pages and when nothing is translated. */
export const officialOf = (t: T, title: string, k?: TitleParts | null): string | null => (k ? t.official(k.name) : t.official(title));

/** A package's label as NHAI writes it ("Pkg 3", "Pkg-XV-A") in the page's words ("Package 3"); any other label (a
 *  name) in the page's language where it has one, else as written. */
export const packageLabel = (t: T, label: string): string => {
  const m = /^Pkg[\s-]*0*(.+)$/i.exec(label.trim());
  return m ? t('related.package_n', {n: m[1]}) : t.named(label);
};

