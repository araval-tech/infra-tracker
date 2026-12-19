// Map labels as a DOM overlay with our own collision pass: state names and cities/towns in one priority list.
//
// Why DOM and not a MapLibre symbol layer: MapLibre draws text from glyph PBFs and does no complex-script shaping,
// so Devanagari and Telugu come out with broken conjuncts and misplaced vowel signs. The browser's own text engine
// (HarfBuzz in Chrome/Firefox, CoreText in Safari) shapes them correctly, so the same renderer works for the English
// labels now and for Hindi / Telugu later (setLocale). Cost stays low: only labels of the current zoom tier inside the
// viewport get a node, each node is measured once, placement is arithmetic on a coarse grid, and every frame
// writes only transforms and opacity (no layout).
import type * as ML from 'maplibre-gl';

export type LabelItem = {
  id: string;
  kind: 'state' | 'place' | 'station';
  text: string;
  /** names by locale, e.g. {hi: 'करीमनगर', te: 'కరీంనగర్'} */
  local?: Record<string, string>;
  lon: number;
  lat: number;
  /** the label may show from this zoom */
  minZoom: number;
  /** places: 0 national capital, 1 state capital, 2 city 1M+, 3 city 100k+, 4 town; states: -1; stations: 5 */
  cls: number;
  /** states: bbox area in square degrees (a state too small on screen gets no label) */
  area?: number;
  /** stations: an interchange or end station on a metro page; labelled from the city view and placed before towns */
  key?: boolean;
  /** base priority within its group (lower is placed first) */
  order: number;
  /** a second line under the name (a mapped line's street context: the local-language name) */
  sub?: string;
  /** stations: a mapped line's roundel (a bigger mark, a bigger name) */
  big?: boolean;
  /** places: the radius of what marks the point (a landmark's icon), when it is not the small dot */
  dotR?: number;
  /** places: a landmark's icon instead of the dot (globals.css .ml.lm-<icon>): it shows only with its name */
  icon?: string;
};

/** a marker drawn over the map (Metro mode's city circles): labels keep off its circle, the place labels it sits on
 *  give way, and its own name is placed beside it first */
export type MarkerLabel = {id: string; text: string; lon: number; lat: number; r: number};

type Live = LabelItem & {
  /** the group setItems placed it in (its kind, or 'town': the detail basemap's towns and villages, kind 'place') */
  grp: string;
  /** a marker's name: the marker's radius (its circle stands in for the dot) */
  mr?: number;
  el: HTMLSpanElement | null;
  tx: HTMLSpanElement | null;
  w: number;
  h: number;
  textNow: string;
  /** the text w/h were measured for (sizes survive node recycling) */
  mFor: string;
  shown: boolean;
  flags: string;
  dx: number;
  dy: number;
  noDot: boolean;
};
type Box = [number, number, number, number];
type Spot = {box: Box; dot: Box | null; dx: number; dy: number};

const DOT_R = [4.5, 4, 3, 2.75, 2.25];
/** a mapped line's station roundel's radius at a zoom, with its white rim (transit/fx.ts 'w2t-rnd') */
function roundelR(z: number) {
  const st: [number, number][] = [[8, 2.4], [10.5, 4.6], [12, 7], [13.5, 9], [15, 10.5]];
  if (z <= st[0][0]) return st[0][1] + 1;
  for (let i = 1; i < st.length; i++) if (z <= st[i][0]) return st[i - 1][1] + ((st[i][1] - st[i - 1][1]) * (z - st[i - 1][0])) / (st[i][0] - st[i - 1][0]) + 2;
  return st[st.length - 1][1] + 2.5;
}
const GAP = 3;
const PAD = 2;
const CELL = 64;
const ANCHORS = ['r', 'l', 't', 'b'] as const;
// stations sit on their line, so a name beside the dot usually lies along the line: after the four sides they try the
// four corners (the name starts at the dot and runs above or below the line), which is how transit maps set names
const STATION_ANCHORS = ['r', 'l', 't', 'b', 'tr', 'br', 'tl', 'bl'] as const;

class Grid {
  private cells = new Map<number, Box[]>();
  clear() {
    this.cells.clear();
  }
  private *keys(b: Box) {
    const x0 = Math.floor(b[0] / CELL), x1 = Math.floor(b[2] / CELL), y0 = Math.floor(b[1] / CELL), y1 = Math.floor(b[3] / CELL);
    for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) yield (y + 64) * 4096 + (x + 64);
  }
  add(b: Box) {
    for (const k of this.keys(b)) {
      const c = this.cells.get(k);
      if (c) c.push(b);
      else this.cells.set(k, [b]);
    }
  }
  hits(b: Box, except?: Box) {
    for (const k of this.keys(b)) {
      const c = this.cells.get(k);
      if (c) for (const o of c) if (o !== except && !(b[2] < o[0] || b[0] > o[2] || b[3] < o[1] || b[1] > o[3])) return true;
    }
    return false;
  }
}

export class LabelLayer {
  private items: Live[] = [];
  private sorted: Live[] = [];
  private sortedFor = '';
  private live = new Set<Live>();
  private hard = new Grid();
  private soft = new Grid();
  private dots = [new Grid(), new Grid(), new Grid()]; // reserved dots by class 0, 1, 2
  private reserved: Box[] = [];
  private W = 0;
  private H = 0;
  private reveal = 2;
  private locale = 'en';
  private boost = new Set<string>();
  private pinned: string | null = null;
  private emphasis: string | null = null;
  private route: number[][][] | null = null;
  private routeEnds: number[][] = [];
  /** the lines the stations sit on (a metro page's own lines): station names keep off them when a clear spot exists */
  private lines: number[][][] | null = null;
  private lineSoft = new Grid();
  /** every station dot in view: a station's name never covers another station's dot (it would hide that station) */
  private stnDots = new Grid();
  private markerItems: Live[] = [];
  private onFonts = () => this.remeasure();

  constructor(
    private host: HTMLElement,
    private map: ML.Map,
    private reservedSelector = '.map-tools, .map-legend, .w2t-mapbar, .w2t-mapfoot, .map-filters, .place-pill, .map-note, .maplibregl-ctrl-bottom-right, .maplibregl-ctrl-bottom-left',
  ) {
    this.resize();
    document.fonts?.addEventListener?.('loadingdone', this.onFonts);
  }

  destroy() {
    document.fonts?.removeEventListener?.('loadingdone', this.onFonts);
    this.host.textContent = '';
    this.live.clear();
  }

  /** replace one group's labels: 'state', 'place' (GeoNames), 'station', or 'town' (the detail basemap's towns and
   *  villages from its tiles, placed after the GeoNames places; a label already on screen keeps its node) */
  setItems(group: 'state' | 'place' | 'station' | 'town', items: LabelItem[]) {
    const keep = new Map<string, Live>();
    for (const it of this.items) {
      if (it.grp !== group) continue;
      if (group === 'town' && it.el) keep.set(it.id, it);
      else if (it.el) (it.el.remove(), this.live.delete(it));
    }
    this.items = this.items.filter((it) => it.grp !== group);
    for (const it of items) {
      const old = keep.get(it.id);
      if (old) {
        keep.delete(it.id);
        this.items.push(old);
      } else this.items.push({...it, grp: group, el: null, tx: null, w: 0, h: 0, textNow: '', mFor: '', shown: false, flags: '', dx: NaN, dy: NaN, noDot: false});
    }
    for (const it of keep.values()) (it.el?.remove(), this.live.delete(it));
    this.sortedFor = '';
  }
  /** markers over the map (empty: none) */
  setMarkers(list: MarkerLabel[]) {
    for (const it of this.markerItems) if (it.el) (it.el.remove(), this.live.delete(it));
    this.markerItems = list.map((m) => ({id: 'mk:' + m.id, kind: 'place', grp: 'marker', text: m.text, lon: m.lon, lat: m.lat, minZoom: 0, cls: 1, order: 0, mr: m.r, el: null, tx: null, w: 0, h: 0, textNow: '', mFor: '', shown: false, flags: '', dx: NaN, dy: NaN, noDot: true}));
  }
  /** 0 nothing, 1 state names and capitals, 2 everything (the intro reveals in steps) */
  setReveal(level: 0 | 1 | 2) {
    this.reveal = level;
  }
  setLocale(locale: string) {
    this.locale = locale;
    this.remeasure();
  }
  /** labels that win over everything else and show from a lower zoom (towns along the project's route) */
  setBoost(ids: Iterable<string>) {
    this.boost = new Set(ids);
    this.sortedFor = '';
  }
  /** one label placed first and emphasised (a searched town or state) */
  setPinned(id: string | null) {
    this.pinned = id;
    this.sortedFor = '';
  }
  /** a state label shown in the emphasis style (selected state) */
  setEmphasis(id: string | null) {
    this.emphasis = id;
  }
  /** the selected route: labels avoid covering it when they can */
  setRoute(parts: number[][][] | null) {
    this.route = parts;
    this.routeEnds = parts ? parts.flatMap((l) => [l[0], l[l.length - 1]]) : [];
  }
  setLines(parts: number[][][] | null) {
    this.lines = parts;
  }
  resize() {
    this.W = this.host.clientWidth;
    this.H = this.host.clientHeight;
    this.measureReserved();
  }

  private measureReserved() {
    const scope = this.host.closest('.stage-inner, .proj-map, .nw-live-map') ?? this.host.parentElement;
    const r0 = this.host.getBoundingClientRect();
    this.reserved = [];
    scope?.querySelectorAll<HTMLElement>(this.reservedSelector).forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.width && r.height && getComputedStyle(el).display !== 'none') this.reserved.push([r.left - r0.left - 4, r.top - r0.top - 4, r.right - r0.left + 4, r.bottom - r0.top + 4]);
    });
  }

  private remeasure() {
    for (const it of this.items) it.mFor = '';
    for (const it of this.live) it.textNow = '';
    this.update(true);
  }

  private textOf(it: Live) {
    return (this.locale !== 'en' && it.local?.[this.locale]) || it.text;
  }

  // national capital, state names (big states first; they keep off the capitals' reserved dots), state capitals,
  // then cities by size; from zoom 7 the bigger cities go before the state names, which matter less once a state
  // fills the screen
  private prio(it: Live, phase: number) {
    if (it.id === this.pinned) return -100;
    if (this.boost.has(it.id)) return -50 + it.cls + it.order / 1e5;
    if (it.kind === 'state') return (phase === 0 ? 1 : 2) + it.order / 1e4;
    // metro stations (all from zoom 10.5; on metro pages interchanges and end stations already at the city view):
    // inside a city they win over the towns and smaller cities, never over the capitals and 1M+ cities
    if (it.kind === 'station') return (phase === 2 || it.key ? 1.3 : 3.5) + it.order / 1e7;
    const base = phase === 0 ? [0, 1.5, 2, 2.5, 3] : [0, 1, 1.2, 1.4, 3];
    if (phase === 2 && it.cls >= 3) return 3 + it.cls / 10 + it.order / 1e6;
    return (base[it.cls] ?? 3.5) + it.order / 1e6;
  }

  private ensureEl(it: Live) {
    if (it.el) return false;
    const el = document.createElement('span');
    el.className = it.kind === 'state' ? 'ml ml-state' : it.kind === 'station' ? 'ml ml-stn' + (it.key ? ' key' : '') + (it.big ? ' big' : '') : it.mr ? 'ml c1 ml-mk nodot' : 'ml c' + it.cls;
    if (it.icon) el.classList.add('lm', 'lm-' + it.icon);
    if (it.kind === 'place') {
      const dot = document.createElement('i');
      dot.className = 'ml-dot';
      el.appendChild(dot);
    }
    const tx = document.createElement('span');
    tx.className = 'ml-t';
    el.appendChild(tx);
    el.style.opacity = '0';
    this.host.appendChild(el);
    it.el = el;
    it.tx = tx;
    it.dx = it.dy = NaN;
    it.shown = false;
    it.flags = '';
    this.live.add(it);
    return true;
  }

  /** Position every label for the current camera. `full` (after a move ends) also drops hidden nodes. */
  update(full = false) {
    const map = this.map;
    if (full) this.measureReserved();
    const {W, H} = this;
    if (!W || !H) return;
    const z = map.getZoom();
    const phase = z < 7 ? 0 : z < 11 ? 1 : 2;
    const key = phase + '|' + this.pinned + '|' + this.boost.size;
    if (key !== this.sortedFor) {
      this.sorted = [...this.items].sort((a, b) => this.prio(a, phase) - this.prio(b, phase));
      this.sortedFor = key;
    }
    const b = map.getBounds();
    const padX = (b.getEast() - b.getWest()) * 0.08;
    const padY = (b.getNorth() - b.getSouth()) * 0.08;
    const [w, s, e, n] = [b.getWest() - padX, b.getSouth() - padY, b.getEast() + padX, b.getNorth() + padY];
    const scale = Math.pow(2, z);

    // candidates for this zoom and viewport
    const cand: Live[] = [];
    for (const it of this.sorted) {
      const pinned = it.id === this.pinned;
      if (!pinned) {
        if (this.reveal === 0) continue;
        if (this.reveal === 1 && !(it.kind === 'state' || it.cls <= 1)) continue;
        if (it.kind === 'station' && this.reveal < 2) continue;
        if (z < (this.boost.has(it.id) ? it.minZoom - 1.5 : it.minZoom)) continue;
        if (it.cls === 2 && z < 3.6) continue; // a phone's national view (zoom ~3) keeps to the capitals
        if (it.kind === 'state' && (it.area ?? 0) * scale < 220) continue;
      }
      if (it.lon < w || it.lon > e || it.lat < s || it.lat > n) continue;
      cand.push(it);
    }
    // markers: the place labels a marker sits on give way to the marker's own name, which goes first
    const mk = this.reveal > 0 ? this.markerItems.filter((it) => it.lon >= w && it.lon <= e && it.lat >= s && it.lat <= n) : [];
    const mkPts = mk.map((it) => ({p: map.project([it.lon, it.lat]), r: it.mr!}));
    if (mkPts.length) {
      for (let i = cand.length - 1; i >= 0; i--) {
        if (cand[i].kind !== 'place') continue;
        const q = map.project([cand[i].lon, cand[i].lat]);
        if (mkPts.some((m) => Math.hypot(m.p.x - q.x, m.p.y - q.y) < m.r + 8)) cand.splice(i, 1);
      }
      cand.unshift(...mk);
    }
    // create and text the nodes first, then read all sizes in one layout
    const toMeasure: Live[] = [];
    for (const it of cand) {
      this.ensureEl(it);
      const t = this.textOf(it);
      // emphasis changes the type size, so it is applied before measuring and is part of the size key
      const flags = (it.id === this.pinned ? 'p' : '') + (this.boost.has(it.id) ? 'n' : '') + (it.id === this.emphasis ? 'h' : '');
      if (flags !== it.flags) {
        const el = it.el!;
        el.classList.toggle('pin', flags.includes('p'));
        el.classList.toggle('near', flags.includes('n'));
        el.classList.toggle('hl', flags.includes('h'));
        it.flags = flags;
      }
      if (it.textNow !== t) {
        it.tx!.textContent = t;
        if (it.sub && it.sub !== t) {
          const sub = document.createElement('span');
          sub.className = 'ml-sub';
          sub.textContent = it.sub;
          it.tx!.appendChild(sub);
        }
        if (this.locale !== 'en' && t !== it.text) it.tx!.lang = this.locale;
        else it.tx!.removeAttribute('lang');
        it.textNow = t;
      }
      if (it.mFor !== t + '|' + flags) {
        it.dx = it.dy = NaN;
        toMeasure.push(it);
      }
    }
    for (const it of toMeasure) {
      it.w = it.tx!.offsetWidth;
      it.h = it.tx!.offsetHeight;
      it.mFor = it.textNow + '|' + it.flags;
    }

    // obstacles: reserved UI, then the selected route (soft: avoided when possible)
    this.hard.clear();
    this.soft.clear();
    for (const r of this.reserved) this.hard.add(r);
    for (const m of mkPts) this.hard.add([m.p.x - m.r, m.p.y - m.r, m.p.x + m.r, m.p.y + m.r]);
    if (this.route) {
      for (const part of this.route) {
        let prev: ML.Point | null = null;
        for (const c of part) {
          const p = map.project(c as [number, number]);
          if (prev) {
            const d = Math.hypot(p.x - prev.x, p.y - prev.y);
            const steps = Math.min(400, Math.ceil(d / 8));
            for (let k = 0; k <= steps; k++) {
              const x = prev.x + ((p.x - prev.x) * k) / steps, y = prev.y + ((p.y - prev.y) * k) / steps;
              if (x > -10 && y > -10 && x < W + 10 && y < H + 10) this.soft.add([x - 4, y - 4, x + 4, y + 4]);
            }
          }
          prev = p;
        }
      }
    }
    this.lineSoft.clear();
    if (this.lines) {
      for (const part of this.lines) {
        let prev: ML.Point | null = null;
        for (const c of part) {
          const p = map.project(c as [number, number]);
          if (prev && (prev.x > -40 || p.x > -40) && (prev.y > -40 || p.y > -40) && (prev.x < W + 40 || p.x < W + 40) && (prev.y < H + 40 || p.y < H + 40)) {
            const d = Math.hypot(p.x - prev.x, p.y - prev.y);
            const steps = Math.min(200, Math.ceil(d / 8));
            for (let k = 0; k <= steps; k++) {
              const x = prev.x + ((p.x - prev.x) * k) / steps, y = prev.y + ((p.y - prev.y) * k) / steps;
              if (x > -10 && y > -10 && x < W + 10 && y < H + 10) this.lineSoft.add([x - 4, y - 4, x + 4, y + 4]);
            }
          }
          prev = p;
        }
      }
    }
    const ends = this.routeEnds.map((c) => map.project(c as [number, number]));

    // the dots of capitals, big cities and towns on the route are reserved first, so a lesser label can't cover them
    for (const g of this.dots) g.clear();
    const pts = new Map<Live, ML.Point>();
    const ownDot = new Map<Live, Box>();
    for (const it of cand) {
      const p = map.project([it.lon, it.lat]);
      pts.set(it, p);
      if (it.kind === 'place' && !it.mr && (it.cls <= 2 || it.id === this.pinned || this.boost.has(it.id))) {
        const r = it.id === this.pinned ? 5 : this.boost.has(it.id) ? 3.5 : DOT_R[it.cls] ?? 2.5;
        const d: Box = [p.x - r - 1, p.y - r - 1, p.x + r + 1, p.y + r + 1];
        this.dots[Math.min(2, Math.max(0, it.cls))].add(d);
        ownDot.set(it, d);
      }
    }

    this.stnDots.clear();
    const stnDot = new Map<Live, Box>();
    for (const it of cand) {
      if (it.kind !== 'station') continue;
      const p = pts.get(it)!;
      const sr = it.big ? roundelR(z) : 4.5;
      const d: Box = [p.x - sr, p.y - sr, p.x + sr, p.y + sr];
      this.stnDots.add(d);
      stnDot.set(it, d);
    }

    const placed = new Set<Live>();
    for (const it of cand) {
      const pinned = it.id === this.pinned;
      const important = pinned || this.boost.has(it.id);
      const p = pts.get(it)!;
      const mine = ownDot.get(it);
      // a label keeps off the reserved dots of places at least as important as itself (state names: the capitals')
      const upTo = it.kind === 'state' ? 1 : Math.min(2, it.cls);
      const blocked = (b: Box) => this.hard.hits(pad(b)) || this.dots.some((g, k) => k <= upTo && g.hits(b, mine));
      const {w: lw, h: lh} = it;
      let best: Spot | null = null;
      if (it.kind === 'state') {
        // centred on the state's label point, or nudged up / down a line if that spot is taken
        for (const off of [0, -(lh + 3), lh + 3]) {
          const box: Box = [p.x - lw / 2, p.y - lh / 2 + off, p.x + lw / 2, p.y + lh / 2 + off];
          if (inside(box, W, H) && !blocked(box)) {
            best = {box, dot: null, dx: -lw / 2, dy: -lh / 2 + off};
            break;
          }
        }
      } else {
        const r = it.mr ?? it.dotR ?? (it.kind === 'station' ? (it.big ? roundelR(z) : 4.5) : pinned ? 5 : this.boost.has(it.id) ? 3.5 : DOT_R[it.cls] ?? 2.5);
        const dot: Box = [p.x - r, p.y - r, p.x + r, p.y + r];
        const noDot = !!it.mr || ends.some((q) => Math.hypot(q.x - p.x, q.y - p.y) < 7);
        if (it.noDot !== noDot) {
          it.noDot = noDot;
          it.el!.classList.toggle('nodot', noDot);
        }
        let fallback: Spot | null = null;
        // a marker's own circle is in the hard grid already: its name is placed around it, not refused
        if (!this.hard.hits(dot) || pinned || it.mr) {
          // the dot is checked against placed labels only; other reserved dots may sit close to it
          const station = it.kind === 'station';
          for (const a of station ? STATION_ANCHORS : ANCHORS) {
            const dx = a === 'r' ? r + GAP : a === 'l' ? -r - GAP - lw : a === 'tr' || a === 'br' ? r * 0.4 : a === 'tl' || a === 'bl' ? -lw - r * 0.4 : -lw / 2;
            const dy = a === 't' || a === 'tr' || a === 'tl' ? -r - GAP - lh : a === 'b' || a === 'br' || a === 'bl' ? r + GAP : -lh / 2;
            const box: Box = [p.x + dx, p.y + dy, p.x + dx + lw, p.y + dy + lh];
            if (!inside(box, W, H) || blocked(box)) continue;
            if (station && this.stnDots.hits(box, stnDot.get(it))) continue;
            // a station name over its own line is the last choice, not a refusal: the first such spot is kept in
            // case no anchor is clear of the line
            // a mapped line's street context (cls 6 and up) keeps off the page's lines too, with no fallback
            if (this.soft.hits(box) || ((station || it.cls >= 6) && this.lineSoft.hits(box))) {
              if ((important || station) && !fallback) fallback = {box, dot, dx, dy};
              continue;
            }
            best = {box, dot, dx, dy};
            break;
          }
        }
        best = best ?? fallback;
      }
      if (!best) continue;
      this.hard.add(pad(best.box));
      if (best.dot) this.hard.add(best.dot);
      placed.add(it);
      const el = it.el!;
      el.style.transform = `translate(${p.x.toFixed(1)}px,${p.y.toFixed(1)}px)`;
      if (best.dx !== it.dx || best.dy !== it.dy) {
        it.tx!.style.transform = `translate(${best.dx.toFixed(1)}px,${best.dy.toFixed(1)}px)`;
        it.dx = best.dx;
        it.dy = best.dy;
      }
      if (!it.shown) {
        el.style.opacity = '1';
        it.shown = true;
      }
    }
    const keep = full ? new Set(cand) : null;
    for (const it of this.live) {
      if (placed.has(it)) continue;
      if (it.shown) {
        it.el!.style.opacity = '0';
        it.shown = false;
      }
      if (keep && !keep.has(it)) {
        it.el!.remove();
        it.el = it.tx = null;
        it.textNow = '';
        this.live.delete(it);
      }
    }
  }
}

function pad(b: Box): Box {
  return [b[0] - PAD, b[1] - PAD, b[2] + PAD, b[3] + PAD];
}
function inside(b: Box, W: number, H: number) {
  return b[0] >= 1 && b[1] >= 1 && b[2] <= W - 1 && b[3] <= H - 1;
}
