// "Follow": which pages a reader follows, kept in this browser only (localStorage; no account, nothing sent anywhere).
// Every storage access is wrapped: with storage blocked (private mode, a strict browser setting) the Follow button
// hides and the home panel stays away. Changes come from data/changes/recent.json (backend changes_export.py).
import {asset, corridorHref, metroHref, projectHref, railHref} from './paths';
import type {BeMsg} from '@/i18n';

export type FollowKind = 'project' | 'corridor' | 'metro' | 'rail' | 'place';
export type FollowItem = {
  id: string;
  kind: FollowKind;
  title: string;
  href: string;
  /** a place follows its state(s) (state slugs as in index.json) and/or the projects shown there */
  states?: string[];
  ids?: string[];
  /** the data date up to which this reader has seen changes (YYYY-MM-DD); newer `seen` dates count as updates */
  seen: string;
  at: string;
};

export type ChangeKind = 'highway' | 'corridor' | 'state_expressway' | 'metro' | 'rail';
export type ChangeEntry = {
  key: string;
  id: string;
  kind: ChangeKind;
  type: 'status' | 'schedule' | 'cost' | 'progress' | 'event' | 'tender';
  date: string;
  seen: string;
  text: string;
  /** the sentence's structure (strings.en.json "changes.*"): `text` is its English */
  tkey?: string;
  params?: Record<string, unknown>;
  args?: BeMsg['args'];
  count?: number | null;
  text_i18n?: BeMsg;
  url: string;
  name: string;
  name_i18n?: BeMsg;
  states: string[];
  in?: string[];
  via?: string;
};
/** An entry's sentence as a backend field, for t.msg (its own `key` is the entry's id, its string key is `tkey`). */
export const changeMsg = (e: ChangeEntry): BeMsg => (e.text_i18n?.key ? {...e.text_i18n, text: e.text} : {key: e.tkey ?? null, params: e.params ?? null, args: e.args ?? null, count: e.count ?? null, text: e.text});
export type ChangeFile = {today: string; window_days: number; since: string; count: number; entries: ChangeEntry[]; months?: {month: string; path: string; count: number}[]};

const KEY = 'kch-follow';
export const FOLLOW_EVENT = 'kch-follow-change';
const MAX_ITEMS = 200;

/** localStorage when it works (a write and a read succeed), else null. */
export function followStorage(): Storage | null {
  try {
    const s = window.localStorage;
    const probe = '__kch_probe__';
    s.setItem(probe, '1');
    const ok = s.getItem(probe) === '1';
    s.removeItem(probe);
    return ok ? s : null;
  } catch {
    return null;
  }
}

const isItem = (x: unknown): x is FollowItem => {
  const o = x as FollowItem;
  return !!o && typeof o.id === 'string' && typeof o.title === 'string' && typeof o.href === 'string' && typeof o.seen === 'string';
};

/** The followed pages, or null when storage is not available. */
export function readFollows(): FollowItem[] | null {
  const s = followStorage();
  if (!s) return null;
  try {
    const raw = s.getItem(KEY);
    if (!raw) return [];
    const data = JSON.parse(raw);
    return Array.isArray(data?.items) ? data.items.filter(isItem) : [];
  } catch {
    return [];
  }
}

function writeFollows(items: FollowItem[]): boolean {
  const s = followStorage();
  if (!s) return false;
  try {
    s.setItem(KEY, JSON.stringify({v: 1, items: items.slice(0, MAX_ITEMS)}));
  } catch {
    return false;
  }
  try {
    window.dispatchEvent(new CustomEvent(FOLLOW_EVENT));
  } catch {}
  return true;
}

export function isFollowing(id: string): boolean {
  return !!readFollows()?.some((x) => x.id === id);
}

export function addFollow(item: Omit<FollowItem, 'at'>): boolean {
  const items = readFollows();
  if (!items) return false;
  const rest = items.filter((x) => x.id !== item.id);
  return writeFollows([{...item, at: new Date().toISOString()}, ...rest]);
}

export function removeFollow(id: string): boolean {
  const items = readFollows();
  if (!items) return false;
  return writeFollows(items.filter((x) => x.id !== id));
}

/** Mark changes up to `date` as seen, for one followed page or (id null) for all. */
export function markSeen(id: string | null, date: string): boolean {
  const items = readFollows();
  if (!items) return false;
  let changed = false;
  const next = items.map((x) => {
    if ((id === null || x.id === id) && x.seen < date) {
      changed = true;
      return {...x, seen: date};
    }
    return x;
  });
  return changed ? writeFollows(next) : true;
}

export function changeHref(kind: ChangeKind, id: string): string {
  if (kind === 'corridor') return corridorHref(id.replace(/^corridor-/, ''));
  if (kind === 'metro') return metroHref(id);
  if (kind === 'rail') return railHref(id);
  return projectHref(id);
}

/** Whether a change belongs to a followed page: the page itself, a package of a followed corridor or expressway, or
 *  (a place) a project in its states or among its projects. */
export function matches(item: FollowItem, e: ChangeEntry): boolean {
  if (e.id === item.id || e.in?.includes(item.id)) return true;
  if (item.kind !== 'place') return false;
  if (item.ids?.includes(e.id)) return true;
  return !!item.states?.length && !e.via && e.states.some((s) => item.states!.includes(s));
}

/** The change file, plus the month files it points to that a followed page still needs (older than `since`). */
export async function loadChanges(since: string | null): Promise<ChangeFile> {
  const res = await fetch(asset('data/changes/recent.json'), {cache: 'no-cache'});
  if (!res.ok) throw new Error(String(res.status));
  const f = (await res.json()) as ChangeFile;
  const months = (f.months ?? []).filter((m) => since && m.month >= since.slice(0, 7));
  for (const m of months) {
    try {
      const r = await fetch(asset('data/' + m.path), {cache: 'no-cache'});
      if (r.ok) f.entries = f.entries.concat(((await r.json()) as ChangeFile).entries ?? []);
    } catch {}
  }
  return f;
}
