// The words of a share card in one of the site's languages (scripts/og-images.mjs). The pages get theirs from
// src/i18n/index.ts, which Node cannot load as it is (JSON imports, the @/ alias); this is the part of it a card needs,
// made the same way, so a card says what its page says:
//   - the language's own strings, English for a key it lacks or one src/i18n/fallback.json sends to English;
//   - CLDR plural forms, with 0 counted as "other" (pluralForm);
//   - place names in params (states from the reviewed `state_name` strings, any other place from the export's checked
//     names) and project, line and corridor names (`named`, data contract 2.36: the export's i18n/names.<lang>.json);
//   - backend sentences rebuilt from key + params (`msg`, the simple ones a card shows);
//   - Western digits with Indian grouping in every language, as on the pages (src/i18n/index.ts, num).
import {existsSync, readFileSync} from 'node:fs';
import {join} from 'node:path';
import {moneyParts, moneyShortParts, formatDate, yearsMonths, yearsMonthsRounded, groupIndian} from '../src/lib/format.ts';
import {LOCALE_INFO} from '../src/i18n/locales.ts';

const readJson = (p, d) => (existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')) : d);
const lookup = (dict, key) => key.split('.').reduce((o, p) => (o && typeof o === 'object' && p in o ? o[p] : undefined), dict);
const interpolate = (s, params) => (params ? s.replace(/\{(\w+)\}/g, (m, k) => (params[k] === undefined || params[k] === null ? m : String(params[k]))) : s);

/** A name as the pages and the export may both write it (src/i18n/index.ts, nameKey). */
const nameKey = (s) =>
  s
    .replace(/[​-‍﻿]/g, '')
    .replace(/\s+-\s+|\s*–\s*/g, ' – ')
    .replace(/\s+/g, ' ')
    .trim();

/**
 * One language's words for the cards. `root` is app/. English is a language like the others here (its own file, no
 * names to translate), so one code path makes every card.
 */
export function language(root, lang) {
  const en = readJson(join(root, 'src/i18n/en.json'), {});
  const ui = lang === 'en' ? en : readJson(join(root, 'src/i18n', `${lang}.json`), {});
  const fb = readJson(join(root, 'src/i18n/fallback.json'), {});
  const list = lang === 'en' ? [] : [...(fb['*'] ?? []), ...(fb[lang] ?? [])];
  const exact = new Set(list.filter((x) => !x.endsWith('.')));
  const prefixes = list.filter((x) => x.endsWith('.'));
  const inEnglish = (key) => exact.has(key) || exact.has(key.replace(/\.(one|other|zero)$/, '')) || prefixes.some((p) => key.startsWith(p));
  const resolve = (key) => {
    let v = inEnglish(key) ? undefined : lookup(ui, key);
    if (v === undefined && lang !== 'en') v = lookup(en, key);
    return v;
  };
  const tag = LOCALE_INFO[lang].tag;
  const rules = new Intl.PluralRules(tag);
  const plural = (n) => (n === 0 ? 'other' : rules.select(n));

  // names of data (contract 2.36): none in English, none when the review sends `data_names.` to English
  const exported = lang === 'en' || inEnglish('data_names.') ? null : readJson(join(root, 'public/data/i18n', `names.${lang}.json`), null);
  const data = exported ? {places: new Map(Object.entries(exported.places ?? {})), names: new Map()} : null;
  if (data) for (const [k, v] of Object.entries(exported.names ?? {})) if (v) (data.names.set(k, v), data.names.has(nameKey(k)) || data.names.set(nameKey(k), v));
  const states = lang === 'en' || inEnglish('state_name.') ? null : ui.state_name ?? null;
  const STATE_KEY = new Map(Object.entries(en.state_name ?? {}).map(([k, v]) => [v, k]));
  // the backend's sentence strings (the export's strings.<lang>.json), for `msg`
  const be = lang === 'en' ? {} : readJson(join(root, 'public/data', `strings.${lang}.json`), {});

  /** a place, or a list of places ("Gujarat, Maharashtra"), in this language's script; anything else as it is */
  const placeIn = (v) => {
    if (!states && !data) return v;
    const one = (x) => {
      const s = x.trim();
      const k = STATE_KEY.get(s);
      const loc = (k && states?.[k]) || data?.places.get(s) || data?.names.get(s);
      return loc ? x.replace(s, loc) : null;
    };
    const whole = one(v);
    if (whole !== null) return whole;
    if (!v.includes(', ')) return v;
    const parts = v.split(', ').map(one);
    return parts.every((x) => x !== null) ? parts.join(', ') : v;
  };
  const placeParams = (params) => {
    if ((!states && !data) || !params) return params;
    const out = {...params};
    for (const [k, v] of Object.entries(params)) if (typeof v === 'string') out[k] = placeIn(v);
    return out;
  };

  const fill = (v, key, params) => {
    if (v && typeof v === 'object' && 'other' in v) {
      const raw = params?.n ?? 0;
      const n = typeof raw === 'string' ? Number(raw.replace(/[,\s−]/g, '')) : Number(raw);
      v = (n === 0 ? v.zero : undefined) ?? v[plural(n)] ?? v.other;
      params = {...params, n: typeof raw === 'string' ? raw : groupIndian(n)};
    }
    if (typeof v !== 'string') return key;
    return interpolate(v, placeParams(params));
  };
  const t = (key, params) => fill(resolve(key), key, params);
  /** whether this language's own file has the key (no English fallback) */
  const own = (key) => lang === 'en' || (!inEnglish(key) && lookup(ui, key) !== undefined);

  /** a project's, line's or corridor's name in this language, else a place's, else the name as it is
   *  (src/i18n/index.ts, t.named; names the build cut short with "…" are left alone) */
  const named = (name) => {
    if (!name) return '';
    const s = name.trim();
    if (!data && !states) return name;
    const hit = data?.names.get(s) ?? (data?.places.has(s) || STATE_KEY.has(s) ? placeIn(name) : null) ?? data?.names.get(nameKey(s));
    if (hit !== null && hit !== undefined) return hit;
    // the ends of a stretch ("Sonauli – Gorakhpur"): each end a place or name it knows
    if (data && /\s[–-]\s|–/.test(s)) {
      const parts = s.split(/(\s*[–]\s*|\s-\s)/);
      const out = parts.map((x, i) => (i % 2 ? x : data.places.get(x.trim()) ?? data.names.get(x.trim()) ?? (STATE_KEY.has(x.trim()) ? placeIn(x) : null)));
      if (out.every((x) => x !== null && x !== undefined)) return out.join('');
    }
    return name;
  };
  /** whether this language shows the name translated (t.official is not null) */
  const translated = (name) => lang !== 'en' && !!name && named(name) !== name;

  /** a backend sentence ({key, params, text}) in this language; English: its text. null when this language cannot say
   *  it (no key, a sentence with typed arguments, a placeholder left over) */
  const msg = (m) => {
    if (!m) return null;
    if (lang === 'en') return m.text ?? null;
    if (!m.key || m.args || inEnglish(m.key) || typeof be[m.key] !== 'string') return null;
    const out = be[m.key].replace(/\{(\w+)\}/g, (whole, k) => {
      const v = m.params?.[k];
      return v === undefined || v === null ? whole : typeof v === 'string' ? placeIn(v) : String(v);
    });
    return /\{\w+\}/.test(out) ? null : out;
  };

  const months = resolve('locale.months');
  const date = (iso) => formatDate(iso, Array.isArray(months) && months.length === 12 ? months : undefined);
  const money = (inr, short = true) => {
    if (inr == null) return t('money.unknown');
    const p = short ? moneyShortParts(inr) : moneyParts(inr);
    return t('money.' + p.unit, {value: p.value});
  };
  /** "1 yr 7 mo" between two ISO dates */
  const dur = (from, to, round = false) => {
    const {years: y, months: m, days} = (round ? yearsMonthsRounded : yearsMonths)(from, to);
    if (y && m) return t('duration.short.ym', {y, m});
    if (y) return t('duration.short.y', {n: y});
    if (m) return t('duration.short.m', {n: m});
    return t('duration.short.d', {n: days});
  };
  /** "1 year and 9 months" from a count of days (a year 365 days, a month 30; src/i18n/index.ts, movedBy) */
  const movedBy = (days) => {
    const d = Math.abs(Math.round(days));
    const y = Math.floor(d / 365);
    const mo = Math.floor((d % 365) / 30);
    const unit = (u, n) => t(`duration.long.${u}`, {n, y: n, m: n});
    if (y && mo) return t('duration.long.ym', {y: unit('y', y), m: unit('m', mo)});
    if (y) return unit('y', y);
    if (mo) return unit('m', mo);
    return unit('d', d);
  };
  // a name's length as a reader sees it, for the card's type size and where a long name is cut: in an Indic script its
  // graphemes (a conjunct with its vowel signs is one), in English its characters (as the cards always counted)
  const seg = new Intl.Segmenter(tag, {granularity: 'grapheme'});
  const graphemes = (s) => [...seg.segment(s)].map((x) => x.segment);
  const length = lang === 'en' ? (s) => s.length : (s) => graphemes(s).length;
  /** a name cut at a word to at most `max` (with "…") */
  const clip = (s, max) => {
    if (length(s) <= max) return s;
    const head = lang === 'en' ? s.slice(0, max - 3) : graphemes(s).slice(0, max - 3).join('');
    return head.replace(/\s+\S*$/, '') + '…';
  };
  return {lang, tag, t, own, named, place: (s) => (s ? placeIn(s) : ''), translated, msg, date, money, dur, movedBy, length, clip, num: groupIndian};
}
