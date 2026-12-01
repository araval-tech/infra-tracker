'use client';
import {useEffect, useState} from 'react';
import {useT} from './i18n-client';
import {Sun, Moon, Auto} from './icons';
import {THEME_KEY} from '@/lib/theme-script';

export type ThemeMode = 'system' | 'light' | 'dark';
type Mode = ThemeMode;
const KEY = THEME_KEY;

/** The stored choice ('system' when none: the page follows the device, lib/theme-script.ts). */
export function readTheme(): Mode {
  if (typeof document === 'undefined') return 'system';
  const d = document.documentElement.dataset.theme;
  return d === 'light' || d === 'dark' ? d : 'system';
}

/** Set the theme, remember it, and tell the maps (`sync`: repaint now, for a view transition's new snapshot). */
export function setTheme(m: Mode, sync = false) {
  if (m === 'system') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = m;
  try {
    if (m === 'system') localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, m);
  } catch {}
  window.dispatchEvent(new CustomEvent('themechange', {detail: {sync}}));
}

export function ThemeToggle() {
  const t = useT();
  const [mode, setMode] = useState<Mode>('system');
  useEffect(() => setMode(readTheme()), []);
  const next: Record<Mode, Mode> = {system: 'light', light: 'dark', dark: 'system'};
  const apply = (m: Mode) => {
    setMode(m);
    setTheme(m);
  };
  const Icon = mode === 'light' ? Sun : mode === 'dark' ? Moon : Auto;
  return (
    <button
      type="button"
      className="icon-btn"
      onClick={() => apply(next[mode])}
      aria-label={`${t('site.theme.label')}: ${t('site.theme.' + mode)}`}
      title={`${t('site.theme.label')}: ${t('site.theme.' + mode)}`}
    >
      <Icon />
    </button>
  );
}
