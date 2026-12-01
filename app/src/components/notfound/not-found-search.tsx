'use client';
// The site search on the "page not found" page: a place opens the home map on that place; anything with a page of its
// own opens that page (the search box does that itself).
import {SearchBox} from '../search/search-box';
import {useT} from '../i18n-client';

export function NotFoundSearch() {
  const t = useT();
  return <SearchBox onPlace={(p) => location.assign((process.env.NEXT_PUBLIC_BASE_PATH ?? '') + t.href('/?place=' + encodeURIComponent(p.t + ':' + p.n)))} />;
}
