// Contract 2.6 additions for prepare-data.mjs: the evidence gate, the 8-section story, reconciliation notes, the event
// log, cost lineage and linked tenders on every highway card; corridor, metro and rail views; the tender directory;
// and the search rows for corridors, metro lines, metro cities and rail projects.
//
// Evidence gate (documented in DESIGN.md, "Evidence"): a sourced event may feed a plain-language story sentence only
// when it is curated, or its confidence is >= 0.8 (today: tender-portal records 0.8, curated corrections 0.95; rule
// extraction from PIB / Parliament / news tops out at 0.75), or it is a direct PIB match: a PIB release whose title
// names this project (or, for an event inherited from its corridor, the corridor or one of its aliases) and, when the
// title says what happened, says this kind of event. Everything else goes to the event log as "Possible match, not yet
// verified". Cost figures follow the same rule (NHAI's own figure is always shown as NHAI's).
import {existsSync, readFileSync, readdirSync} from 'node:fs';
import {join} from 'node:path';
import {formatDate, parseIso, plainTitle} from '../src/lib/format.ts';
import {companyName, nameWithheld} from '../src/lib/names.ts';
/** the languages of the tender titles besides English (data contract 2.34: hi; 2.36: bn mr te ta gu) */
const OTHER_TITLE_LANGS = ['hi', 'bn', 'mr', 'te', 'ta', 'gu'];

export const FIRM_CONFIDENCE = 0.8;
const readJson = (p) => JSON.parse(readFileSync(p, 'utf8'));
const round = (v, k = 1e4) => Math.round(v * k) / k;
// a tender's estimate in crore: from the rupee amount when there is one, to ₹1,000 below a crore (est_cost_cr has 2
// decimals, so a ₹8.50 lakh works would read ₹9 lakh), to the 2 decimals of est_cost_cr above it
const costCr = (r) => (typeof r.est_cost_inr === 'number' ? (r.est_cost_inr < 1e7 ? round(r.est_cost_inr / 1e7) : round(r.est_cost_inr / 1e7, 100)) : r.est_cost_cr ?? null);

// ---------------------------------------------------------------- names
const GENERIC = new Set(
  (
    'expressway expressways exp economic national corridor corridors inter route routes highway highways greenfield brownfield ' +
    'access controlled section sections package packages pkg phase nh ne km kms from to of the and a an in on at by for with ' +
    'lane lanes laning road roads new project projects development four six eight two 2l 4l 6l 8l ps paved shoulder shoulders ' +
    'spur balance work works construction upgradation gradation rehabilitation widening strengthening improvement state ' +
    'bharatmala pariyojana link via mode epc ham bot dbfot side i ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii ' +
    'xviii xix xx part ch design vill village start end bypass'
  ).split(/\s+/),
);
const tokens = (s) =>
  String(s ?? '')
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
const stemOf = (s) => tokens(s).filter((t) => t.length > 1 && !GENERIC.has(t) && !/^\d+[a-z]?$/.test(t));

/** Name stems (two or more place words) and acronyms (VME, DME) that identify an entity in a release title or quote. */
export function nameStems(names) {
  const phrases = new Set();
  const acr = new Set();
  for (const raw of names) {
    if (!raw) continue;
    const name = String(raw).trim();
    if (/^[A-Z]{3,5}$/.test(name)) {
      acr.add(name);
      continue;
    }
    const cut = name.split(/\(|\[| from | km\b|,/i)[0];
    const st = stemOf(cut);
    if (st.length >= 2) phrases.add(st.join(' '));
  }
  return {phrases: [...phrases], acr: [...acr]};
}
// A name preceded by "on", "along", "near", "across", "over", "under", "at" or "part of" is about works on or beside the
// road ("foot over bridges on the Delhi–Saharanpur–Dehradun Expressway"), not the road itself: not a direct match.
const ON_WORDS = new Set(['on', 'along', 'near', 'across', 'over', 'under', 'at', 'beside', 'alongside']);
function namesIn(text, stems) {
  if (!text) return false;
  const all = tokens(text);
  const keep = [];
  all.forEach((t, i) => {
    if (t.length > 1 && !GENERIC.has(t) && !/^\d+[a-z]?$/.test(t)) keep.push([t, i]);
  });
  const flat = keep.map((k) => k[0]);
  for (const p of stems.phrases) {
    const pt = p.split(' ');
    for (let i = 0; i + pt.length <= flat.length; i++) {
      if (pt.some((w, j) => flat[i + j] !== w)) continue;
      const at = keep[i][1];
      const before = all.slice(Math.max(0, at - 3), at);
      if (before.some((w) => ON_WORDS.has(w)) || /\bpart of\b/.test(before.join(' '))) continue;
      return true;
    }
  }
  for (const a of stems.acr) if (new RegExp('\\b' + a + '\\b').test(text)) return true;
  return false;
}
/**
 * Why an event may feed the story: 'curated' | 'tender' | 'confidence' | 'pib_title' | null. A direct PIB match is a
 * release whose *title* names the entity: a quote naming it is what the rule extractor already matched on (about four
 * in five right), so it does not count on its own. `stems` = the card's own names; `chainStems` (corridor names and
 * aliases) count only for events inherited from the corridor.
 */
export function firmEvent(e, stems, chainStems = null) {
  if (e.curated || e.extractor === 'curated') return 'curated';
  if ((e.confidence ?? 0) >= FIRM_CONFIDENCE) return e.extractor === 'tender' ? 'tender' : 'confidence';
  const use = e.inherited_from && chainStems ? {phrases: [...stems.phrases, ...chainStems.phrases], acr: [...stems.acr, ...chainStems.acr]} : stems;
  const srcs = e.sources?.length ? e.sources : [{source: e.source, title: null, quote: e.quote, quote_verified: e.quote_verified}];
  for (const s of srcs) {
    if (s.source !== 'pib' || s.quote_verified === false) continue;
    if (s.title && namesIn(s.title, use) && titleFits(s.title, e.type ?? String(e.event_type ?? '').replace(/^enrich_/, ''))) return 'pib_title';
  }
  return null;
}
// When a release title says what happened ("dedicates", "approves", "lays foundation", "receives bids"), the event must
// be of that kind: "PM dedicates … section of Delhi Mumbai Expressway" is not a foundation stone for the whole road.
const TITLE_VERBS = [
  [/inaugurat|dedicat|\bopens?\b|opened|throws open|open to traffic|complet/i, ['inauguration', 'opened', 'opened_trial', 'completion']],
  [/trial|testing/i, ['opened_trial', 'opened']],
  [/foundation/i, ['foundation_stone']],
  [/approves?|approval|sanction/i, ['sanction', 'cost_revision']],
  [/\bawards?\b|awarded|letter of award/i, ['award', 'appointed_date']],
  [/\bbids?\b|tender|terminat/i, ['termination', 'retender', 'bid_l1']],
  [/\bL-?1\b|lowest bidder|emerged lowest/i, ['bid_l1']],
];
function titleFits(title, type) {
  const said = TITLE_VERBS.filter(([re]) => re.test(title));
  if (!said.length || type === 'status_under_construction') return true;
  return said.some(([, types]) => types.includes(type));
}
function firmCost(c, stems, titleByUrl) {
  if (c.source === 'nhai_dl' || c.extractor === 'registry') return 'registry';
  if (c.curated || c.extractor === 'curated') return 'curated';
  if ((c.confidence ?? 0) >= FIRM_CONFIDENCE) return 'confidence';
  if (c.source === 'pib') {
    const title = titleByUrl.get(c.source_url);
    if (title && namesIn(title, stems)) return 'pib_title';
  }
  return null;
}

// ---------------------------------------------------------------- backend sentences (contract 2.19)
// Every sentence the export writes reaches the page as its structure, not as finished English: {key, params, args?,
// count?, text}. A page prints it with t.msg(field) in its reader's language (English: `text`, as exported). A field
// whose text is another sentence than its own key makes carries that sentence's structure in `text_i18n`; a plain
// string carries it in a sibling `<name>_i18n`. A string with neither (data, or an export before 2.19) is {text}.
const isField = (f) => !!f && typeof f === 'object' && typeof (f.key ?? f.tkey) === 'string' && typeof f.text === 'string';
export const asMsg = (f, text) => {
  const o = {key: f.key ?? f.tkey, params: f.params ?? {}};
  if (f.args && Object.keys(f.args).length) o.args = f.args;
  if (f.count !== null && f.count !== undefined) o.count = f.count;
  o.text = text;
  return o;
};
/** a backend sentence for the view model: a plain field, or a string with its `<name>_i18n` sibling */
export function bm(x, sib) {
  if (x === null || x === undefined || x === '') return null;
  if (typeof x === 'string') return isField(sib) ? asMsg(sib, x) : {text: x};
  if (typeof x !== 'object' || typeof x.text !== 'string') return null;
  return asMsg(isField(x.text_i18n) ? x.text_i18n : x, x.text);
}
/** a list of strings with its `<name>_i18n` sibling list ([field | null, ...]) */
export const bmList = (xs, sibs) => (Array.isArray(xs) ? xs.map((x, i) => bm(x, Array.isArray(sibs) ? sibs[i] : null)).filter(Boolean) : []);

// ---------------------------------------------------------------- small helpers
const precisionOf = (d) => parseIso(d)?.precision ?? 'day';
const srcRef = (s) => ({label: s.label ?? s.source ?? 'Source', url: s.url ?? s.source_url ?? null, kind: s.source ?? null, title: s.title ?? null, date: s.doc_date ?? s.date ?? s.as_of ?? null, quote: s.quote ?? null, note: s.note ?? null});
function dedupSrc(list) {
  const seen = new Set();
  const out = [];
  for (const s of list) {
    const k = (s.url ?? '') + '|' + (s.url ? '' : s.label);
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(s);
  }
  return out;
}
const lineSrc = (l) => dedupSrc((l.sources ?? []).map((s) => ({label: s.label ?? s.source, url: s.url ?? null, kind: s.source ?? null, date: s.as_of ?? null})));
const EVENT_LINE = new Set(['story.status.event', 'story.when.open_since', 'story.when.planned', 'story.late.opened_after', 'story.late.opened_after_range', 'story.next.planned']);
const LATE_LINE = new Set(['late', 'story.late.opened_after', 'story.late.opened_after_range']);

/** Sentence helpers that need the export's own English strings (strings.en.json): the text of a part of a sentence,
 *  labels and event titles keyed from structured values, the "late by" part of a late text. */
export function sentences(strings) {
  // English from a spec (contract 2.19 `args`), with the export's own strings: the text of a part of a sentence
  const beStr = (k) => (typeof strings[k] === 'string' ? strings[k] : undefined);
  const form = (n) => (n === 1 ? 'one' : 'other');
  const fillEn = (tpl, params, args) => tpl.replace(/\{(\w+)\}/g, (m, k) => (args?.[k] ? specText(args[k]) : params?.[k] ?? m));
  function humanEn(days) {
    const y = Math.floor(days / 365), mo = Math.floor((days % 365) / 30);
    const unit = (u, n) => fillEn(beStr(`unit.${u}.${form(n)}`) ?? `{n} ${u}`, {n});
    const parts = [y ? unit('year', y) : '', mo ? unit('month', mo) : ''].filter(Boolean);
    if (!parts.length) return unit('day', days);
    return parts.length === 2 ? fillEn(beStr('human.join') ?? '{a} and {b}', {a: parts[0], b: parts[1]}) : parts[0];
  }
  function specText(s) {
    if (s === null || s === undefined) return '';
    if (typeof s !== 'object') return String(s);
    if (s.t === 'date') return formatDate(s.v, undefined, s.p ?? undefined);
    if (s.t === 'days') return humanEn(Math.abs(s.n));
    if (s.t === 'delta') return s.n ? fillEn(beStr(s.n > 0 ? 'delta.later' : 'delta.earlier') ?? '{human}', {human: humanEn(Math.abs(s.n))}) : beStr('delta.same') ?? '';
    if (s.t === 'list') {
      const items = (s.items ?? []).map(specText).filter(Boolean);
      return items.length <= 1 ? items[0] ?? '' : items.slice(0, -1).join(beStr('list.sep') ?? ', ') + ' ' + (beStr('list.and') ?? 'and') + ' ' + items[items.length - 1];
    }
    if (s.t === 'msg') {
      const tpl = (s.count !== null && s.count !== undefined ? beStr(`${s.key}.${form(s.count)}`) : undefined) ?? beStr(s.key);
      return tpl === undefined ? '' : fillEn(tpl, s.params, s.args);
    }
    return '';
  }
  /** one part of a backend sentence (a value of its `args`) as a sentence of its own: {key, params, args, count, text} */
  const specMsg = (s) => (s && typeof s === 'object' && s.t === 'msg' ? asMsg(s, specText(s)) : null);
  /** a label the export writes from its strings file for a structured value (a corridor's kind, a rail project's kind):
   *  keyed when the key's English is the label as exported, so the page shows it in its language */
  const labelMsg = (text, key, sib) => (!text ? null : isField(sib) || beStr(key) !== text ? bm(text, sib) : {key, params: {}, text});
  /** a sourced event's title (enrich_extract.event_title: its type, date kind and section), keyed when the export's
   *  own `title_i18n` is absent and today's strings make the title exactly; else the title as given */
  function titleMsg(e, text) {
    if (isField(e.title_i18n)) return asMsg(e.title_i18n, text);
    const type = String(e.type ?? e.event_type ?? '').replace(/^enrich_/, '');
    // a type the strings file has no label for is named by its own words, as the backend names it
    let spec = beStr(`enrich.ev.${type}`) ? {t: 'msg', key: `enrich.ev.${type}`, params: {}} : null;
    let label = spec ? null : type.replace(/_/g, ' ');
    const wrap = (key, params) => {
      spec = spec ? {t: 'msg', key, params, args: {event: spec}} : {t: 'msg', key, params: {...params, event: label}};
      label = null;
    };
    if (e.date_kind === 'planned' && beStr('enrich.ev.planned')) wrap('enrich.ev.planned', {});
    if (e.section && beStr('enrich.ev.section')) wrap('enrich.ev.section', {section: e.section});
    return spec && specText(spec) === e.title ? asMsg(spec, text) : {text};
  }
  /** "Late by 11 months (333 days)": the part of a late text that says by how much, as a sentence of its own (the
   *  export's own part when the text is a 2.19 field, else made from the count of days as the export makes it) */
  function lateBy(days, sib) {
    const own = specMsg(sib?.args?.late_by);
    if (own) return own;
    if (!days) return null;
    if (days >= 30) {
      const human = humanEn(days);
      return asMsg({key: 'late.by_human', params: {human, days}, args: {human: {t: 'days', n: days}}}, fillEn(beStr('late.by_human') ?? '', {human, days}));
    }
    return asMsg({key: `late.by_days.${form(days)}`, params: {days}, count: days}, fillEn(beStr(`late.by_days.${form(days)}`) ?? '', {days}));
  }
  /** whether an event title says itself that the event is planned (enrich.ev.planned, perhaps inside enrich.ev.section) */
  const saysPlanned = (m) => m?.key === 'enrich.ev.planned' || (m?.key === 'enrich.ev.section' && m.args?.event?.key === 'enrich.ev.planned');
  /** a planned event's title without its "(planned)" (the row carries a "Planned" tag instead) */
  const plannedEvent = (p) => p?.args?.event ?? (p?.params?.event !== undefined && p?.params?.event !== null ? String(p.params.event) : null);
  function unplanned(m) {
    if (m?.key === 'enrich.ev.planned') {
      const ev = plannedEvent(m);
      return typeof ev === 'string' ? {text: ev} : specMsg(ev) ?? m;
    }
    if (!saysPlanned(m)) return m;
    const ev = plannedEvent(m.args.event);
    if (ev === null) return m;
    const params = {...m.params}, args = {...m.args};
    if (typeof ev === 'string') (params.event = ev), delete args.event;
    else args.event = ev;
    const f = {key: m.key, params, args};
    return asMsg(f, specText({t: 'msg', ...f}));
  }
  return {specText, specMsg, labelMsg, titleMsg, lateBy, saysPlanned, unplanned};
}

export function createExtra({dir, AS_OF, simplify, bboxOf, statusIndex}) {
  // backend strings, for the few fallback sentences the evidence gate needs (same wording as the backend's own)
  const strings = existsSync(join(dir, 'strings.en.json')) ? readJson(join(dir, 'strings.en.json')) : {};
  const bt = (key, params = {}) => {
    let v = strings[key];
    if (v === undefined) v = strings[key + (Number(params.n ?? params.count) === 1 ? '.one' : '.other')];
    if (typeof v !== 'string') return key;
    return v.replace(/\{(\w+)\}/g, (m, k) => (params[k] ?? m));
  };
  const {specText, specMsg, labelMsg, titleMsg, lateBy, saysPlanned, unplanned} = sentences(strings);
  const corridorsMin = existsSync(join(dir, 'corridors.min.json')) ? readJson(join(dir, 'corridors.min.json')).rows : [];
  const corridorRow = new Map(corridorsMin.map((r) => [r.id, r]));
  const stats = {lines: 0, held: 0, events: 0, firm: 0, unmatched: 0, why: {}, recon: 0, recon_shown: 0};

  // ---------------------------------------------------------------- story + evidence for one card
  function processCard(card, {names, chainNames = [], scheduled, done, late}) {
    const stems = nameStems(names);
    const chainStems = chainNames.length ? nameStems(chainNames) : null;
    const sourced = (card.events ?? []).filter((e) => String(e.event_type ?? '').startsWith('enrich_'));
    const why = new Map();
    for (const e of sourced) {
      const w = firmEvent(e, stems, chainStems);
      why.set(e.id, w);
      stats.events++;
      if (w) (stats.firm++, (stats.why[w] = (stats.why[w] ?? 0) + 1));
    }
    const titleByUrl = new Map();
    for (const e of sourced) for (const s of e.sources ?? []) if (s.title && s.url) titleByUrl.set(s.url, s.title);
    for (const r of card.reconciliation ?? []) for (const s of r.sources ?? []) if (s.title && s.url) titleByUrl.set(s.url, s.title);

    // reconciliation notes
    const recon = (card.reconciliation ?? []).map((r) => {
      const ev = r.event ? sourced.find((e) => e.id === r.event) : null;
      const firm = ev ? !!why.get(ev.id) : r.sources?.length ? !!firmEvent({sources: r.sources}, stems, chainStems) : true;
      return {kind: r.kind, severity: r.severity, msg: bm(r.text) ?? {text: ''}, key: r.text?.key ?? null, note: r.note ?? null, date: r.event_date ?? null, firm, sources: dedupSrc((r.sources ?? []).map(srcRef))};
    });

    // cost figures: identical figures (amount, basis, kind) collapse into one row that lists every source
    const costRows = [];
    for (const c of card.costs ?? []) {
      const w = firmCost(c, stems, titleByUrl);
      const src = {label: c.source_label ?? c.source, url: c.source_url ?? null, kind: c.source, date: c.as_of_date ?? c.observed_on ?? null, quote: c.evidence ?? null, firm: !!w};
      const same = costRows.find((x) => x.amount_cr === c.amount_cr && x.basis === c.basis && x.kind === c.cost_kind && !x.registry && c.source !== 'nhai_dl');
      if (same) {
        same.sources.push(src);
        if (w && !same.firm) (same.firm = true, (same.why = w));
        if (src.date && (!same.as_of || src.date < same.as_of)) same.as_of = src.date;
        continue;
      }
      costRows.push({
        id: c.id,
        kind: c.cost_kind,
        basis: c.basis ?? 'unknown',
        amount_cr: c.amount_cr,
        as_of: c.as_of_date ?? null,
        observed: c.observed_on ?? null,
        registry: c.source === 'nhai_dl',
        packages: c.packages ? [c.packages, c.packages_of ?? c.packages] : null,
        scope_note: c.scope_note ?? null,
        note: bm(c.note, c.note_i18n),
        firm: !!w,
        why: w,
        ids: [c.id],
        sources: [src],
      });
    }
    for (const r of costRows) {
      // the firm source first
      r.sources.sort((a, b) => Number(b.firm) - Number(a.firm));
      for (const c of card.costs ?? []) if (!r.ids.includes(c.id) && r.sources.some((s) => s.url === c.source_url && c.amount_cr === r.amount_cr)) r.ids.push(c.id);
    }
    const cs = card.cost_summary ?? {};
    const compare = (cs.comparisons ?? []).map((x) => ({a: x.a, b: x.b, comparable: !!x.comparable, a_cr: x.a_amount_cr, b_cr: x.b_amount_cr, delta_cr: x.delta_cr, pct: x.pct, note: bm(x.note, x.note_i18n)}));
    const costsLog = costRows.length ? {rows: costRows, compare, note: bm(cs.note, cs.note_i18n)} : null;
    const costFirm = (amountText, urls) => {
      const amt = Number(String(amountText ?? '').replace(/,/g, ''));
      const hit = costRows.filter((r) => Math.abs(r.amount_cr - amt) < 0.01 && (!urls.size || r.sources.some((s) => urls.has(s.url))));
      return hit.length ? hit.some((r) => r.firm && r.sources.some((s) => s.firm && (!urls.size || urls.has(s.url)))) : false;
    };

    // story: the backend's 8 sections, gated
    const matchEvents = (l) => {
      const urls = new Set((l.sources ?? []).map((s) => s.url).filter(Boolean));
      const p = l.params ?? {};
      const title = p.event ?? p.opened ?? null;
      let hit = sourced.filter((e) => (!p.date || formatDate(e.date) === p.date) && (!title || e.title === title) && (!urls.size || (e.sources ?? []).some((s) => urls.has(s.url)) || urls.has(e.source_url)));
      if (!hit.length) hit = sourced.filter((e) => (!p.date || formatDate(e.date) === p.date) && (!urls.size || (e.sources ?? []).some((s) => urls.has(s.url)) || urls.has(e.source_url)));
      return hit;
    };
    const story = [];
    const usedCost = new Set();
    for (const sec of card.story ?? []) {
      const lines = [];
      let held = 0;
      let reportedKept = 0;
      const notes = [];
      for (const l of sec.lines ?? []) {
        if (l.key === 'story.none') continue;
        stats.lines++;
        let firm = true;
        if (EVENT_LINE.has(l.key)) {
          const m = matchEvents(l);
          if (!m.length) stats.unmatched++;
          firm = m.some((e) => why.get(e.id));
        } else if (l.key === 'story.cost.reported') {
          firm = costFirm(l.params?.cost, new Set((l.sources ?? []).map((s) => s.url).filter(Boolean)));
          if (!firm) {
            // the same figure, verified through another source (PIB names the road where the news item doesn't):
            // say it with that source, in the backend's own words
            const amt = Number(String(l.params?.cost ?? '').replace(/,/g, ''));
            const row = costRows.find((r) => r.firm && !r.registry && Math.abs(r.amount_cr - amt) < 0.01);
            const fs = row?.sources.find((x) => x.firm);
            if (fs && !usedCost.has(row.id)) {
              usedCost.add(row.id);
              reportedKept++;
              const params = {...l.params, source: fs.label, date: fs.date ? formatDate(fs.date) : ''};
              const args = {...(l.args ?? {})};
              delete args.source;
              delete args.date;
              if (fs.date) args.date = {t: 'date', v: String(fs.date).slice(0, 10)};
              lines.push({key: l.key, msg: asMsg({key: l.key, params, args}, bt('story.cost.reported', params)), sources: [{label: fs.label, url: fs.url, kind: fs.kind, date: fs.date}]});
              continue;
            }
          } else {
            const amt = Number(String(l.params?.cost ?? '').replace(/,/g, ''));
            const row = costRows.find((r) => Math.abs(r.amount_cr - amt) < 0.01);
            if (row) {
              if (usedCost.has(row.id)) continue;
              usedCost.add(row.id);
            }
          }
          if (firm) reportedKept++;
        } else if (l.key.startsWith('recon.')) {
          const r = recon.find((x) => x.msg.text === l.text);
          firm = r ? r.firm : true;
        } else if (l.key.startsWith('cmp.') || l.key === 'story.cost.not_comparable') {
          notes.push(l);
          continue;
        }
        if (!firm) {
          held++;
          stats.held++;
          continue;
        }
        lines.push({key: l.key, msg: bm(l), sources: lineSrc(l), late: LATE_LINE.has(l.key) || (l.key === 'story.late.corridor' && Number(l.params?.late) > 0), recon: l.key.startsWith('recon.') || undefined});
      }
      if (reportedKept) for (const l of notes) lines.push({key: l.key, msg: bm(l), sources: lineSrc(l), note: true});
      // fallbacks when the gate held back the only sentence
      if (sec.key === 'late' && !lines.length && held && done) lines.push({key: 'story.late.done_no_opening', msg: {key: 'story.late.done_no_opening', params: {}, text: bt('story.late.done_no_opening')}, sources: [{label: 'NHAI Data Lake', url: card.source?.url ?? null, kind: 'nhai_dl'}]});
      if (sec.key === 'when_ready' && !lines.length && held && scheduled) lines.push({key: 'story.when.scheduled', msg: {key: 'story.when.scheduled', params: {date: formatDate(scheduled)}, args: {date: {t: 'date', v: scheduled}}, text: bt('story.when.scheduled', {date: formatDate(scheduled)})}, sources: [{label: 'NHAI Data Lake', url: card.source?.url ?? null, kind: 'nhai_dl'}]});
      if (sec.key === 'late' && late) for (const ln of lines) if (ln.key === 'late') ln.late = true;
      story.push({key: sec.key, label: sec.label, lines, held, gap: !lines.length});
    }

    // event log: every sourced event, newest first, with the gate's verdict
    const chainName = (id) => (id ? corridorRow.get(id)?.name ?? id : null);
    const events = sourced
      .map((e) => ({
        id: e.id,
        date: e.date,
        precision: precisionOf(e.date),
        title: titleMsg(e, plainTitle(e.title)),
        type: e.type ?? e.event_type.replace(/^enrich_/, ''),
        date_kind: e.date_kind,
        date_basis: e.date_basis ?? null,
        scope: e.scope ?? 'whole',
        section: e.section ?? null,
        confidence: e.confidence ?? null,
        extractor: e.extractor ?? null,
        curated: !!e.curated,
        inherited: chainName(e.inherited_from),
        firm: !!why.get(e.id),
        why: why.get(e.id) === 'confidence' && e.promoted ? e.promoted : why.get(e.id) ?? null,
        quote: e.quote ?? null,
        quote_verified: e.quote_verified ?? null,
        extra: e.extra && Object.keys(e.extra).length ? e.extra : null,
        promoted: e.promoted ?? null,
        sources: dedupSrc((e.sources?.length ? e.sources : [{source: e.source, url: e.source_url, label: e.source}]).map(srcRef)),
      }))
      .sort((a, b) => String(b.date ?? '').localeCompare(String(a.date ?? '')));
    // a title that says itself the event is planned ("Opened to traffic (planned)") needs no "planned" tag beside it
    for (const e of events) if (saysPlanned(e.title)) e.planned_title = true;
    // and the title without it, where a page names the event on its own ("Inaugurated (planned)" -> "Inaugurated")
    for (const e of events) if (e.title.key === 'enrich.ev.planned') e.bare = unplanned(e.title);

    // Reconciliation notes follow the same gate: only notes resting on a verified event go up top. The others are
    // attached to their event in the log (already labelled "Possible match, not yet verified"), never shown above it.
    const shownRecon = [];
    for (const r of recon) {
      stats.recon++;
      if (r.firm) {
        shownRecon.push(r);
        stats.recon_shown++;
        continue;
      }
      const raw = (card.reconciliation ?? []).find((x) => (x.text?.text ?? '') === r.msg.text);
      const ev = raw?.event ? events.find((e) => e.id === raw.event) : null;
      if (ev) ev.recon_note = r.msg;
      else events.push({id: 'recon-' + stats.recon, date: r.date, precision: precisionOf(r.date), title: r.msg, type: 'reconciliation', date_kind: 'reported', date_basis: null, scope: 'whole', section: null, confidence: null, extractor: null, curated: false, inherited: null, firm: false, why: null, quote: null, quote_verified: null, sources: r.sources});
    }
    const tenders = (card.tenders ?? []).map(tenderRow);
    return {story, recon: shownRecon, events, costs: costsLog, tenders, stems};
  }

  // ---------------------------------------------------------------- tenders
  function tenderRow(r) {
    return {
      id: r.id,
      tid: r.tender_id ?? null,
      ref: r.ref ?? null,
      title: r.title,
      tp: r.title_plain ?? null, // contract 2.34: the readable title per language
      org: r.org ?? null,
      portal: r.portal ?? null,
      sector: r.sector ?? null,
      kind: r.kind ?? null,
      mode: r.mode ?? null,
      state: r.state ?? null,
      district: r.district ?? null,
      published: r.published ?? null,
      due0: r.closing_original ?? null,
      due: r.closing_current ?? null,
      ext: r.extensions ?? null,
      ext_basis: r.extensions_basis ?? null,
      corr: r.corrigenda_seen ?? null,
      slip: r.days_slipped ?? null,
      cost: costCr(r),
      est: !!r.est_cost_is_estimate,
      status: r.status ?? 'live',
      project: linked(r.project),
      url: r.url ?? null,
      via: r.link?.via ?? null,
      // contract 2.45: read from FreeTender's open data (who gave it, its licence, the portal it was read from)
      ...(r.aggregator ? {agg: r.aggregator} : {}),
      // a project card's tender history (contract 2.12): tenders, NHAI MIS contracts and curated awards, oldest first
      h: r.entry
        ? {
            entry: r.entry,
            date: r.date ?? null,
            since: r.listed_since ?? null,
            work: r.work ?? null,
            km: Array.isArray(r.km) && r.km.length === 2 ? r.km : null,
            outcome: r.outcome ? {key: r.outcome.key, date: r.outcome.date ?? null, contractor: companyName(r.outcome.contractor), withheld: nameWithheld(r.outcome.contractor) || undefined, amount_cr: r.outcome.amount_cr ?? null, ...(r.outcome.read ? {read: r.outcome.read} : {})} : null,
            sources: (r.sources ?? []).filter((s) => s && s.url).map((s) => ({label: s.label ?? null, url: s.url})),
          }
        : undefined,
    };
  }
  const tIndex = existsSync(join(dir, 'tenders/index.json')) ? readJson(join(dir, 'tenders/index.json')) : null;
  /** project id -> tender rows, for metro / rail cards (NHAI cards carry their own `tenders`) */
  function tendersByProject(prefixes) {
    const out = new Map();
    if (!tIndex) return out;
    const files = [];
    for (const s of tIndex.states ?? []) {
      const f = join(dir, s.file ?? `tenders/${s.slug}.json`);
      if (!existsSync(f)) continue;
      const doc = readJson(f);
      if (doc.split) for (const d of doc.districts ?? []) (d.file && existsSync(join(dir, d.file)) ? files.push(join(dir, d.file)) : null);
      else files.push(doc);
    }
    for (const f of files) {
      const doc = typeof f === 'string' ? readJson(f) : f;
      for (const r of doc.rows ?? []) if (r.project && prefixes.some((p) => r.project.startsWith(p))) {
        if (!out.has(r.project)) out.set(r.project, []);
        out.get(r.project).push(tenderRow(r));
      }
    }
    return out;
  }
  // A tender may be linked to a project that has no page of its own (one only a register lists): no link to it.
  // prepare-data.mjs sets the ids once it knows them; the browser gets the same list in d/tenders.json (`np`) for the
  // state files it reads as the backend wrote them.
  let noPage = new Set();
  const setNoPage = (ids) => (noPage = new Set(ids));
  const linked = (id) => (id && !noPage.has(id) ? id : null);
  // contract 2.29: when the portals are down. Copied only when the export has it, so an older export builds the same files.
  const outageOf = (x) => (x?.outage?.read ? {outage: x.outage} : {});
  function tenderSummary() {
    if (!tIndex) return null;
    return {
      as_of: tIndex.today,
      ...outageOf(tIndex),
      totals: tIndex.totals,
      sectors: tIndex.sectors,
      kinds: tIndex.kinds,
      closed_days: tIndex.closed_days,
      // contract 2.35: extended_live (pushed back among the live ones, the count beside "N live"), own_portal_not_read
      // (the state's own tender portal is not read); every portal's last good read, not only a down one's
      states: (tIndex.states ?? []).map((s) => ({name: s.name, slug: s.slug, split: !!s.split, tenders: s.tenders, live: s.live ?? 0, extended: s.extended, extended_live: s.extended_live ?? s.extended, est_cr: s.est_cost_cr_total, by_sector: s.by_sector, linked: s.linked, ...(s.via_aggregator_live ? {via_agg_live: s.via_aggregator_live} : {}), districts: (s.districts ?? []).map((d) => ({name: d.name, slug: d.slug, n: d.tenders, live: d.live ?? 0})), ...outageOf(s), ...(s.own_portal_not_read ? {own_portal_not_read: s.own_portal_not_read} : {})})),
      portals: (tIndex.portals ?? []).map((p) => ({key: p.key, name: p.name, state: p.state, url: p.url, status: p.status, reason: p.reason, tenders: p.tenders, enabled: p.enabled, ...(p.last_read ? {last_read: p.last_read} : {}), ...(p.outage && p.last_read ? {outage: p.outage} : {})})),
      // contract 2.45: the aggregators some rows came from (FreeTender), for the count lines' attribution
      ...(tIndex.aggregators?.length ? {aggregators: tIndex.aggregators} : {}),
      most_extended: (tIndex.most_extended ?? []).map((r) => ({id: r.id, portal: r.portal, state: r.state, org: r.org, title: r.title, tp: r.title_plain ?? null, sector: r.sector, ext: r.extensions, slip: r.days_slipped, due0: r.closing_original, due: r.closing_current, project: linked(r.project), ...(r.aggregator ? {agg: r.aggregator} : {})})),
      closing_soon: closingSoon(),
      biggest: biggestOpen(),
    };
  }
  /** Every exported transport tender row (state files, or their district files when split). */
  function allTenderRows() {
    const out = [];
    if (!tIndex) return out;
    for (const s of tIndex.states ?? []) {
      const f = join(dir, s.file ?? `tenders/${s.slug}.json`);
      if (!existsSync(f)) continue;
      const doc = readJson(f);
      if (doc.split) {
        for (const d of doc.districts ?? []) if (d.file && existsSync(join(dir, d.file))) out.push(...(readJson(join(dir, d.file)).rows ?? []));
      } else out.push(...(doc.rows ?? []));
    }
    return out;
  }
  /** The headline ("N live tenders") must be the sum of the states' live counts (incl. state not known): the state
   * list once showed all rows (live + closed in the last 60 days) labelled "live". Throws when they do not add up. */
  function checkTenderCounts() {
    if (!tIndex) return;
    const st = tIndex.states ?? [];
    const live = st.reduce((a, s) => a + (s.live ?? 0), 0);
    const all = st.reduce((a, s) => a + (s.tenders ?? 0), 0);
    if (live !== tIndex.totals.live || all !== tIndex.totals.tenders)
      throw new Error(`tenders: states add up to ${live} live / ${all} rows, totals say ${tIndex.totals.live} / ${tIndex.totals.tenders}`);
    // the same one level down: a state page says "N live tenders" on top and counts its districts under it. The
    // district counts once were all rows (Uttar Pradesh: 4,158 live on top, 10,506 in "pick a district").
    for (const s of st) {
      const d = s.districts ?? [];
      if (!d.length) continue;
      if (d.some((x) => typeof x.live !== 'number')) throw new Error(`tenders: ${s.slug}: a district has no live count (re-run tracker citizen-export)`);
      const dl = d.reduce((a, x) => a + x.live, 0);
      const da = d.reduce((a, x) => a + (x.tenders ?? 0), 0);
      if (dl !== (s.live ?? 0) || da !== (s.tenders ?? 0)) throw new Error(`tenders: ${s.slug}: districts add up to ${dl} live / ${da} rows, the state says ${s.live} / ${s.tenders}`);
    }
  }
  /**
   * d/tsearch.json: one compact index of every exported tender for the /tenders/ search (lazy-loaded on first
   * focus / filter). rows: [id, tid, ref|0, title, org#, portal#, sector#, kind#, state#, district#|-1, published,
   * closing first, closing now, extensions|null, ext basis#, corrigenda seen|null, days slipped|null, value cr|null,
   * estimate 1|0, live 1|0, project|0, readable English title|0 (contract 2.34)]; "#" = index into the dictionary of
   * that column. `hi`: the readable Hindi titles in row order (0 where there is none), written to d/tsearch-hi.json
   * for the Hindi pages only.
   */
  function tenderSearchIndex() {
    if (!tIndex) return null;
    const dicts = {org: [], portal: [], url: [], sector: [], kind: [], state: [], district: [], basis: [], agg: []};
    const maps = Object.fromEntries(Object.keys(dicts).map((k) => [k, new Map()]));
    const ix = (k, v) => {
      if (v === null || v === undefined || v === '') return -1;
      let i = maps[k].get(v);
      if (i === undefined) maps[k].set(v, (i = dicts[k].push(v) - 1));
      return i;
    };
    const rows = [];
    const local = {}; // contract 2.34 (hi) and 2.36 (bn mr te ta gu): the readable titles in each language, row order
    for (const r of allTenderRows()) {
      const p = ix('portal', r.portal);
      if (p >= 0 && dicts.url[p] === undefined) dicts.url[p] = r.url ?? null;
      const d0 = (r.closing_original ?? '').slice(0, 10) || 0;
      const d1 = (r.closing_current ?? '').slice(0, 10) || 0;
      rows.push([
        r.id, r.tender_id ?? 0, r.ref && r.ref !== r.tender_id ? r.ref : 0, r.title ?? '', ix('org', r.org), p, ix('sector', r.sector), ix('kind', r.kind),
        ix('state', r.state), ix('district', r.district), (r.published ?? '').slice(0, 10) || 0, d0 === d1 ? 0 : d0, d1,
        r.extensions ?? null, ix('basis', r.extensions_basis), r.corrigenda_seen ?? null, r.days_slipped ?? null,
        costCr(r), r.est_cost_is_estimate ? 1 : 0, r.status === 'live' ? 1 : 0, linked(r.project) ?? 0,
        r.title_plain?.en ?? 0,
        // contract 2.45: the aggregator a row was read from (FreeTender), its notice page, the portal it read it from
        r.aggregator ? ix('agg', JSON.stringify({...r.aggregator, page: undefined})) : -1,
        r.aggregator?.page ? r.aggregator.page : 0,
      ]);
      for (const l of OTHER_TITLE_LANGS) (local[l] ??= []).push(r.title_plain?.[l] ?? 0);
    }
    return {as_of: tIndex.today, ...dicts, rows, local};
  }
  /** The 20 open tenders closing soonest: the /tenders/ list before its search index is loaded. */
  function closingSoon(n = 20) {
    const today = tIndex?.today ?? '';
    return allTenderRows()
      .filter((r) => r.status === 'live' && (r.closing_current ?? '').slice(0, 10) >= today)
      .sort((a, b) => String(a.closing_current).localeCompare(String(b.closing_current)) || String(a.id).localeCompare(String(b.id)))
      .slice(0, n)
      .map(tenderRow);
  }
  /** The 20 biggest open tenders: the /tenders/ list before its search index is loaded. Same set and order as the
   * page's default once it is (tender-search.tsx: status live, value high to low, rows in file order on a tie). */
  function biggestOpen(n = 20) {
    return allTenderRows()
      .filter((r) => r.status === 'live')
      .map((r, i) => [r, i])
      .sort((a, b) => (b[0].est_cost_cr ?? -1) - (a[0].est_cost_cr ?? -1) || a[1] - b[1])
      .slice(0, n)
      .map(([r]) => tenderRow(r));
  }
  /** d/tenders.json: the directory the browser needs to lazy-load a state's or district's file */
  function tenderDirectory() {
    if (!tIndex) return null;
    const states = [];
    for (const s of tIndex.states ?? []) {
      if (!s.name) continue;
      const f = join(dir, s.file ?? `tenders/${s.slug}.json`);
      const doc = existsSync(f) ? readJson(f) : null;
      states.push({
        n: s.name,
        s: s.slug,
        sp: s.split ? 1 : 0,
        c: s.live ?? 0, // live tenders: every line that shows it says "live" (rows listed = live + recently closed)
        x: s.extended,
        d: (doc?.districts ?? s.districts ?? []).map((d) => [d.name ?? '', d.slug, d.live ?? 0, d.extended ?? 0, d.file ? 1 : 0]),
      });
    }
    const np = [...new Set(allTenderRows().map((r) => r.project).filter((id) => id && noPage.has(id)))];
    return {as_of: tIndex.today, sectors: tIndex.sectors.filter((x) => x.key !== 'non_transport').map((x) => x.key), kinds: tIndex.kinds.map((x) => x.key), states, np};
  }

  /** .data/nh.json: MoRTH's NH lists (contract 2.20, nh/index.json), one row per NH number, with the live tenders that
   *  name it as tender rows (the ones in tenders/; an id the tender files no longer hold is dropped). null without the file. */
  function nhList() {
    const f = join(dir, 'nh/index.json');
    if (!existsSync(f)) return null;
    const ix = readJson(f);
    const live = new Map(allTenderRows().filter((r) => r.status === 'live').map((r) => [r.id, r]));
    const rows = {};
    for (const r of ix.rows ?? []) {
      const {nh, tenders, ...rest} = r;
      rows[nh] = {...rest, tenders: (tenders ?? []).map((id) => live.get(id)).filter(Boolean).map(tenderRow)};
    }
    return {as_of: ix.today, sources: ix.sources ?? {}, rule: ix.tender_rule ?? null, rows};
  }

  return {bm, bmList, specMsg, labelMsg, titleMsg, unplanned, saysPlanned, lateBy, setNoPage, processCard, tenderRow, tendersByProject, tenderSummary, tenderDirectory, tenderSearchIndex, checkTenderCounts, nhList, stats, corridorsMin, corridorRow, bt, readJson, round, simplify, bboxOf, statusIndex, AS_OF};
}
