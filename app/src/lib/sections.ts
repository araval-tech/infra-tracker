// The site's sections: the top bar's switcher and the phone tab bar (components/chrome.tsx), and the inline head
// script that marks the current one on <html data-sec> before the first paint (lib/vt-script.ts), so the filled pill
// is in place in the page's first frame and a cross-document view transition can slide it to the next section.
// Client-safe: no imports.

export type Sec = 'highways' | 'metro' | 'rail' | 'tenders' | 'firms';

/** In bar order. `label`: the short name (the switcher and the tab bar); `title`: the long one (tooltip). The two
 *  firm lists share one place: Builders, which links Agencies; the pill is lit on both. */
export const SECTIONS: {sec: Sec; href: string; label: string; title: string}[] = [
  {sec: 'highways', href: '/highways/', label: 'w2s.tab.highways', title: 'nav.highways'},
  {sec: 'metro', href: '/metro/', label: 'w2s.tab.metro', title: 'nav.metro'},
  {sec: 'rail', href: '/rail/', label: 'w2s.tab.rail', title: 'nav.rail'},
  {sec: 'tenders', href: '/tenders/', label: 'w2s.tab.tenders', title: 'nav.tenders'},
  {sec: 'firms', href: '/builders/', label: 'w2s.tab.firms', title: 'w2s.nav.firms_title'},
];

/** The first part of an English path -> its section (project, corridor and state-road pages belong to Highways). */
export const SEC_OF: Record<string, Sec> = {
  highways: 'highways', p: 'highways', c: 'highways', s: 'highways',
  metro: 'metro', m: 'metro',
  rail: 'rail', r: 'rail',
  tenders: 'tenders',
  builders: 'firms', builder: 'firms', agencies: 'firms', agency: 'firms',
};

/** "/hi/m/x/" -> 'metro'; the home page, state hubs and the reading pages have none. */
export function sectionOf(path: string): Sec | null {
  const m = /^\/(?:(?:hi|bn|mr|te|ta|gu)\/)?([a-z-]+)\//.exec(path);
  return (m && SEC_OF[m[1]]) || null;
}
