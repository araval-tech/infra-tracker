'use client';
import {track} from '@/lib/analytics';
import {useEffect, useId, useRef, useState} from 'react';
import {withBase} from '@/components/link';
import type {SearchPlace} from '@/lib/model';
import {useT} from '../i18n-client';
import {SearchIcon, Close} from '../icons';
import {loadSearch, search, ensureNear, placeTypeKey, type Hit, type Prepared} from './search-index';
import {projectHref, corridorHref, metroHref, metroCityHref, railHref} from '@/lib/paths';
import {STATUS_KEYS} from '@/lib/status';
import {list, dots} from '@/i18n';
import type {PanelTarget} from '../shell/panel';

const UNKNOWN = STATUS_KEYS.indexOf('unknown');
/** "City, district and MP seat" / "City, district and 2 MP seats": the kinds one search result covers */
function groupKinds(t: ReturnType<typeof useT>, g: SearchPlace[]) {
  const seats = g.filter((p) => p.t === 'pc').length;
  const kinds = [g.some((p) => p.t === 'city') ? 'city' : null, g.some((p) => p.t === 'district') ? 'district' : null, seats ? 'seats' : null].filter((x): x is string => !!x);
  // the first word starts the line: English writes it with a capital (`search.kind_first.*`); a language without
  // case has no such key of its own and keeps its one word
  return list(t, kinds.map((k, i) => (i ? t('search.kind.' + k, {n: seats}) : t.first(['search.kind_first.' + k, 'search.kind.' + k], {n: seats}))));
}

/** `onItem`: the living map's in-page panel (components/shell); returns false when it cannot show the item, and the
 *  result then opens its page as before. `onKind`: a project, metro line or rail work picked (its id), before its panel
 *  or page opens: the home page switches to its mode */
export function SearchBox({onPlace, onProject, onItem, onKind, initial = ''}: {onPlace: (p: SearchPlace) => void; onProject?: (id: string) => void; onItem?: (target: PanelTarget) => boolean; onKind?: (id: string) => void; initial?: string}) {
  const t = useT();
  // a full page load, like every other in-site link (src/components/link.tsx), to this language's page when it has one
  const go = (href: string) => location.assign(withBase(t.href(href)));
  const id = useId();
  const [q, setQ] = useState(initial);
  const [ix, setIx] = useState<Prepared | null>(null);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => setQ(initial), [initial]);

  const warm = () => {
    if (ix || loading) return;
    setLoading(true);
    loadSearch(t.locale)
      .then(setIx)
      .catch(() => {})
      .finally(() => setLoading(false));
  };
  const found = ix && q.trim() ? search(ix, q) : null;
  // on English pages the index holds English (Latin) names only: a query in an Indian script finds nothing, and says
  // why; another language's pages also find the names in that language (contract 2.36)
  const indic = /[\u0900-\u0DFF]/.test(q) && t.locale === 'en';
  const hits: Hit[] = found?.hits ?? [];
  // a misspelling read as another word ("godra" -> Godhra): say so above the results
  const corrected = found?.corrected ?? null;
  // statistics (only after consent): that the box was used and whether it found anything, once per search; never the words
  const counted = useRef(false);
  const hasHits = hits.length > 0;
  const typed = q.trim().length;
  useEffect(() => {
    if (!typed) {
      counted.current = false;
      return;
    }
    if (!ix || typed < 2 || counted.current || q === initial) return;
    const timer = setTimeout(() => {
      counted.current = true;
      track('site_search', {matched: hasHits ? 'yes' : 'no'});
    }, 1500);
    return () => clearTimeout(timer);
  }, [ix, typed, hasHits, q, initial]);

  const choose = (h: Hit | undefined) => {
    if (!h) return;
    setOpen(false);
    if (!counted.current) {
      counted.current = true;
      track('site_search', {matched: 'yes'});
    }
    if (h.kind === 'place') {
      setQ(h.place.n);
      if (h.place.t === 'city' && ix) ensureNear(ix, h.place).then(onPlace);
      else onPlace(h.place);
    } else if (h.kind === 'project') {
      setQ(h.project[1]);
      onKind?.(h.project[0]);
      if (h.project[8] && onItem?.({kind: 'project', id: h.project[0]})) {
        /* opened in place */
      } else if (h.project[8]) go(projectHref(h.project[0]));
      else onProject?.(h.project[0]);
    } else if (h.kind === 'corridor') {
      setQ(h.corridor[1]);
      onKind?.(h.corridor[0]);
      if (h.corridor[5] && !onItem?.({kind: 'corridor', id: h.corridor[0]})) go(corridorHref(h.corridor[0]));
    } else if (h.kind === 'metro') {
      setQ(h.metro[1]);
      onKind?.(h.metro[0]);
      if (h.metro[4] && !onItem?.({kind: 'metro', id: h.metro[0]})) go(metroHref(h.metro[0]));
    } else if (h.kind === 'city') {
      setQ(h.city[1]);
      onKind?.('metro-' + h.city[0]);
      if (h.city[4]) go(metroCityHref(h.city[0]));
    } else {
      setQ(h.rail[1]);
      onKind?.(h.rail[0].startsWith('rail-') || h.rail[0].startsWith('hsr-') || h.rail[0].startsWith('dfc-') ? h.rail[0] : 'rail-' + h.rail[0]);
      if (h.rail[4] && !onItem?.({kind: 'rail', id: h.rail[0]})) go(railHref(h.rail[0]));
    }
    input.current?.blur();
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setOpen(true);
      setActive((a) => Math.min(a + 1, Math.max(0, hits.length - 1)));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((a) => Math.max(0, a - 1));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      choose(hits[active] ?? hits[0]);
    } else if (e.key === 'Escape') {
      setOpen(false);
    } else if (e.key === 'Tab') {
      // leaving by keyboard: the list goes at once, so it never covers the next control while it has focus (the blur's
      // delay is for a tap on a suggestion)
      setOpen(false);
    }
  };

  const listId = id + 'list';
  const showList = open && q.trim().length > 0;
  return (
    <div className="search" role="search">
      <label htmlFor={id + 'q'}>{t('home.search_label')}</label>
      <div className="search-field">
        <SearchIcon />
        <input
          ref={input}
          id={id + 'q'}
          type="search"
          role="combobox"
          aria-expanded={showList}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={showList && hits[active] ? `${id}o${active}` : undefined}
          autoComplete="off"
          enterKeyHint="search"
          placeholder={t('home.search_placeholder')}
          value={q}
          onFocus={() => {
            warm();
            setOpen(true);
          }}
          onPointerEnter={warm}
          onChange={(e) => {
            warm();
            setQ(e.target.value);
            setActive(0);
            setOpen(true);
          }}
          onKeyDown={onKey}
          onBlur={() => setTimeout(() => setOpen(false), 120)}
        />
        {q ? (
          <button
            type="button"
            className="icon-btn"
            aria-label={t('search.clear')}
            onClick={() => {
              setQ('');
              input.current?.focus();
            }}
          >
            <Close />
          </button>
        ) : null}
      </div>
      <p className="search-hint">{t('home.search_hint')}</p>
      {t.locale !== 'en' && !ix?.hasLocal ? <p className="search-hint">{t('i18n.search_latin')}</p> : null}
      {showList ? (
        <ul className="suggest" role="listbox" id={listId} aria-label={t('search.listbox')}>
          {!ix ? (
            <li className="s-empty" role="option" aria-selected="false" aria-disabled="true">
              {t('search.loading')}
            </li>
          ) : hits.length === 0 ? (
            <li className="s-empty" role="option" aria-selected="false" aria-disabled="true">
              {indic ? t('i18n.search_latin') : t('search.no_results', {q})}
            </li>
          ) : (
            <>
            {corrected ? (
              <li className="s-corrected" role="presentation">
                {t('search.corrected', {q: corrected.replace(/(^|\s)([a-z])/g, (_, a: string, b: string) => a + b.toUpperCase())})}
              </li>
            ) : null}
            {hits.map((h, i) => (
              <li
                key={i}
                id={`${id}o${i}`}
                role="option"
                aria-selected={i === active}
                onMouseDown={(e) => e.preventDefault()}
                onMouseEnter={() => setActive(i)}
                onClick={() => choose(h)}
              >
                {h.kind === 'place' ? (
                  <>
                    <span className="s-name">{t.place(h.place.n)}</span>
                    <span className="s-meta">
                      {h.place.s ? t('search.in', {state: h.place.s}) : ''}
                      {h.group
                        ? (h.place.s ? t('list.dot') : '') + groupKinds(t, h.group)
                        : h.place.t !== 'city' || h.place.near
                          ? (h.place.s ? t('list.dot') : '') + t('search.highways_n', {n: h.place.p.filter((i) => ix.projects[i] && ix.projects[i][2] !== UNKNOWN).length})
                          : ''}
                    </span>
                    <span className="s-type">{h.group ? t('search.type.place') : t(placeTypeKey(h.place))}</span>
                  </>
                ) : h.kind === 'project' ? (
                  <>
                    <span className="s-name">{t.named(h.project[1])}</span>
                    {/* the kind of work when it is not construction (maintenance, safety, other: contract 2.22) */}
                    <span className="s-meta">{h.project[17] ? t('wc.' + ({m: 'maintenance', s: 'safety', o: 'other'} as Record<string, string>)[h.project[17]]) + t('list.dot') : ''}{h.project[7]}</span>
                    <span className="s-type">{t('search.type.project')}</span>
                  </>
                ) : h.kind === 'corridor' ? (
                  <>
                    <span className="s-name">{t.named(h.corridor[1])}</span>
                    <span className="s-meta">
                      {h.corridor[8] ? t('search.part_of', {name: t.named(h.corridor[8])}) + t('list.dot') : ''}
                      {t('search.corridor_meta', {n: h.corridor[6]})}
                      {h.corridor[7] ? <span className="late">{t('list.dot')}{t('search.corridor_late', {n: h.corridor[7]})}</span> : null}
                      {!h.corridor[5] ? t('list.dot') + t('search.not_in_preview') : ''}
                    </span>
                    <span className="s-type s-type-c">{t(h.corridor[8] ? 'search.type.section' : 'search.type.corridor')}</span>
                  </>
                ) : h.kind === 'metro' ? (
                  <>
                    <span className="s-name">
                      <i className="s-sw" style={{background: h.metro[6] || 'var(--metro-neutral)'}} aria-hidden="true" />
                      {t.named(h.metro[1])}
                    </span>
                    <span className="s-meta">
                      {dots(t, [t.place(h.metro[2]), t('metro.status.' + h.metro[3]), !h.metro[4] ? t('search.not_in_preview') : null])}
                    </span>
                    <span className="s-type s-type-m">{t('search.type.metro')}</span>
                  </>
                ) : h.kind === 'city' ? (
                  <>
                    <span className="s-name">{t('metro.city_title', {city: h.city[1]})}</span>
                    <span className="s-meta">
                      {dots(t, [t('search.metro_city_meta', {n: h.city[3]}), h.city[5].split('|').join(t('list.comma')), !h.city[4] ? t('search.not_in_preview') : null])}
                    </span>
                    <span className="s-type s-type-m">{t('search.type.metro_city')}</span>
                  </>
                ) : (
                  <>
                    <span className="s-name">{t.named(h.rail[1])}</span>
                    <span className="s-meta">
                      {dots(t, [h.rail[5], h.rail[2].split(', ').map((x) => t.place(x)).join(t('list.comma')), t('rail.status_short.' + h.rail[3]), !h.rail[4] ? t('search.not_in_preview') : null])}
                    </span>
                    <span className="s-type s-type-r">{t('search.type.rail')}</span>
                  </>
                )}
              </li>
            ))}
            </>
          )}
        </ul>
      ) : null}
    </div>
  );
}
