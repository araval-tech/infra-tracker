// Place labels and map callouts as DOM, positioned from the map each frame. This keeps Barlow on the map
// without a glyph server, and lets labels animate like the rest of the film.
export class Labels {
  constructor(map, root) {
    this.map = map;
    this.root = root;
    this.items = new Map();
  }
  // kind: 'city' | 'town' | 'callout'
  add(key, lngLat, html, kind = 'city') {
    let it = this.items.get(key);
    if (!it) {
      const el = document.createElement('div');
      el.className = `lbl lbl-${kind}`;
      el.innerHTML = html;
      this.root.appendChild(el);
      it = {el, lngLat, kind, html};
      this.items.set(key, it);
    } else if (it.html !== html) {
      it.el.innerHTML = html;
      it.html = html;
    }
    it.lngLat = lngLat;
    return it;
  }
  remove(key) {
    const it = this.items.get(key);
    if (it) {
      it.el.remove();
      this.items.delete(key);
    }
  }
  clear(prefix = '') {
    for (const k of [...this.items.keys()]) if (k.startsWith(prefix)) this.remove(k);
  }
  // opacity per key (0 hides); y-offset for entrance motion
  place(key, opacity, dy = 0, scale = 1) {
    const it = this.items.get(key);
    if (!it) return;
    if (opacity <= 0.01) {
      if (it.el.style.visibility !== 'hidden') it.el.style.visibility = 'hidden';
      return;
    }
    const p = this.map.project(it.lngLat);
    const W = this.root.clientWidth, H = this.root.clientHeight;
    // hide what is off screen or too close to the horizon of a pitched view
    const horizon = this.map.getPitch() > 40 ? H * 0.16 : -40;
    if (!isFinite(p.x) || p.x < -80 || p.x > W + 80 || p.y < horizon || p.y > H + 40) {
      it.el.style.visibility = 'hidden';
      return;
    }
    it.el.style.visibility = 'visible';
    it.el.style.opacity = String(Math.min(1, opacity));
    it.el.style.transform = `translate3d(${p.x.toFixed(1)}px, ${(p.y + dy).toFixed(1)}px, 0) scale(${scale.toFixed(3)})`;
  }
  hideAll(prefix = '') {
    for (const [k, it] of this.items) if (k.startsWith(prefix)) it.el.style.visibility = 'hidden';
  }
}
