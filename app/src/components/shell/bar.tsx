'use client';
// The top bar's working parts (docs/redesign/shell.md): the search button (and its "/" shortcut), the Night | Field
// Atlas switch, and the compact control that holds the language menu and the theme on tablets and phones. The bar
// itself, the section switcher and the phone tab bar are server markup (components/chrome.tsx); these islands are
// small and load nothing big until asked (the search dialog's code comes on first open, or on pointing at it).
import {useCallback, useEffect, useId, useRef, useState} from 'react';
import dynamic from 'next/dynamic';
import {useT} from '../i18n-client';
import {SearchIcon, Moon, Sun, Auto} from '../icons';
import {LangMenu, type MenuItem} from '../lang/lang-menu';
import {readTheme, setTheme, type ThemeMode} from '../theme-toggle';
import {withBase} from '../link';
import {prefersReduced} from '@/lib/motion';
import {currentTier} from '@/lib/tier';

const loadDialog = () => import('./search-dialog');
const SearchDialog = dynamic(() => loadDialog().then((m) => m.SearchDialog), {ssr: false});

/** typing in a field: "/" is a character there, not the shortcut */
const typing = (el: EventTarget | null) => {
  const e = el as HTMLElement | null;
  return !!e && (e.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName));
};

/** Wide stage pages scroll their sheet, not the window: with nothing focused, the page keys (Page Up / Down, Space,
 *  arrows, Home / End) would scroll the window, which cannot move. They scroll the sheet instead. */
function useSheetKeys() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
      const a = document.activeElement;
      if (a && a !== document.body && a !== document.documentElement) return;
      if (!matchMedia('(min-width: 1024px)').matches || document.querySelector('dialog[open]')) return;
      let s: HTMLElement | null = null;
      try {
        s = document.querySelector<HTMLElement>('.lm-home, .frame:has(.map-slot, .f-map, .w2-mapcol)');
      } catch {}
      if (!s || s.scrollHeight <= s.clientHeight) return;
      const page = s.clientHeight * 0.875;
      const d = ({PageDown: page, PageUp: -page, ' ': e.shiftKey ? -page : page, ArrowDown: 48, ArrowUp: -48, Home: -s.scrollHeight, End: s.scrollHeight} as Record<string, number>)[e.key];
      if (d === undefined) return;
      e.preventDefault();
      s.scrollBy({top: d, behavior: prefersReduced() ? 'auto' : 'smooth'});
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, []);
}

/** Search: the home page's own box when it is on the page (its results open in place), else the same search in a
 *  dialog. "/" opens it from anywhere but a text field. */
export function SearchButton() {
  const t = useT();
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  useSheetKeys();
  const go = useCallback(() => {
    const own = document.querySelector<HTMLInputElement>('.lm-home .hero .search input');
    if (own && own.getClientRects().length) {
      own.focus({preventScroll: true});
      own.scrollIntoView({block: 'center', behavior: prefersReduced() ? 'auto' : 'smooth'});
      return;
    }
    setOpen(true);
  }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || typing(e.target)) return;
      if (document.querySelector('dialog[open]')) return;
      e.preventDefault();
      go();
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [go]);
  const warm = () => void loadDialog().catch(() => {});
  return (
    <>
      <button ref={btn} type="button" className="bar-btn bar-search" aria-haspopup="dialog" aria-keyshortcuts="/" title={t('w2s.search.key')} onClick={go} onPointerEnter={warm} onFocus={warm}>
        <SearchIcon />
        <span className="bar-lab">{t('w2s.search.open')}</span>
        <kbd aria-hidden="true">/</kbd>
      </button>
      {open ? (
        <SearchDialog
          onClose={() => {
            setOpen(false);
            btn.current?.focus({preventScroll: true});
          }}
        />
      ) : null}
    </>
  );
}

type Eff = 'light' | 'dark';
const effective = (m: ThemeMode): Eff => (m === 'system' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : m);

/** Change the theme with a circular reveal from the control (a same-document view transition of the whole page as
 *  one picture); instant under reduced motion, on the low tier and where view transitions are missing. */
function pickTheme(m: ThemeMode, from: HTMLElement | null) {
  const before = effective(readTheme());
  const doc = document as Document & {startViewTransition?: (cb: () => void) => {finished: Promise<void>}};
  if (before === effective(m) || !from || !doc.startViewTransition || prefersReduced() || currentTier() === 'low') return setTheme(m);
  const root = document.documentElement;
  const r = from.getBoundingClientRect();
  const x = r.left + r.width / 2;
  const y = r.top + r.height / 2;
  root.style.setProperty('--vt-x', Math.round(x) + 'px');
  root.style.setProperty('--vt-y', Math.round(y) + 'px');
  root.style.setProperty('--vt-r', Math.ceil(Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y))) + 'px');
  root.classList.add('theme-vt');
  const done = () => root.classList.remove('theme-vt');
  try {
    // the maps repaint inside the update (themechange with sync), so the new picture already has the new colours
    doc.startViewTransition(() => setTheme(m, true)).finished.then(done, done);
  } catch {
    done();
    setTheme(m);
  }
}

/** Night | Field Atlas, and "match device" (the default: no stored choice). The lit segment is drawn from
 *  html[data-theme] and the system preference by CSS, so it is right in the first frame; aria-pressed follows. */
export function ThemeSwitch() {
  const t = useT();
  const [mode, setMode] = useState<ThemeMode>('system');
  const [eff, setEff] = useState<Eff | null>(null);
  useEffect(() => {
    const sync = () => {
      const m = readTheme();
      setMode(m);
      setEff(effective(m));
    };
    sync();
    const mq = matchMedia('(prefers-color-scheme: dark)');
    mq.addEventListener('change', sync);
    addEventListener('themechange', sync);
    return () => {
      mq.removeEventListener('change', sync);
      removeEventListener('themechange', sync);
    };
  }, []);
  const pick = (m: ThemeMode) => (e: React.MouseEvent<HTMLButtonElement>) => pickTheme(m, e.currentTarget);
  return (
    <div className="tsw" role="group" aria-label={t('site.theme.label')}>
      <button type="button" className="tsw-opt" data-k="dark" aria-pressed={eff ? eff === 'dark' : undefined} title={t('w2s.theme.night')} onClick={pick('dark')}>
        <Moon />
        <span className="tsw-lab">{t('w2s.theme.night')}</span>
      </button>
      <button type="button" className="tsw-opt" data-k="light" aria-pressed={eff ? eff === 'light' : undefined} title={t('w2s.theme.atlas')} onClick={pick('light')}>
        <Sun />
        <span className="tsw-lab">{t('w2s.theme.atlas')}</span>
      </button>
      <button type="button" className="tsw-opt tsw-auto" data-k="system" aria-pressed={eff ? mode === 'system' : undefined} aria-label={t('site.theme.system')} title={t('site.theme.system')} onClick={pick('system')}>
        <Auto />
      </button>
    </div>
  );
}

const Tune = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round">
    <path d="M4 7h9M17 7h3M4 17h3M11 17h9" />
    <circle cx="15" cy="7" r="2.2" />
    <circle cx="9" cy="17" r="2.2" />
  </svg>
);

/** The language menu and the theme switch: in the bar on wide screens, behind one compact control below 1024 px
 *  (with About, which has left the bar for the footer strip). Rendered once, so each control exists once. */
export function BarTools({langs, about}: {langs: MenuItem[]; about: string}) {
  const t = useT();
  const id = useId();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent) {
        // the language list closes first (lang-menu.tsx), then the panel
        if (e.key !== 'Escape' || box.current?.querySelector('details[open]')) return;
        setOpen(false);
        btn.current?.focus();
      } else if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('keydown', close);
    document.addEventListener('pointerdown', close);
    return () => {
      document.removeEventListener('keydown', close);
      document.removeEventListener('pointerdown', close);
    };
  }, [open]);
  return (
    <div className="bar-more" ref={box} data-open={open ? 'true' : undefined}>
      <button ref={btn} type="button" className="bar-btn bar-more-btn" aria-expanded={open} aria-controls={id} title={t('w2s.menu.open')} onClick={() => setOpen((o) => !o)}>
        <Tune />
        <span className="sr-only">{t('w2s.menu.open')}</span>
      </button>
      <div className="bar-more-panel" id={id}>
        {langs.length > 1 ? <LangMenu items={langs} /> : null}
        <ThemeSwitch />
        <a className="bar-more-link" href={withBase(t.href(about))}>
          {t('site.about')}
        </a>
      </div>
    </div>
  );
}
