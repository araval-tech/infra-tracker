'use client';
// Motion for the hub, list and directory pages (wave 2 of the living map, docs/redesign/motion.md). The charts and
// tiles are server-rendered in their final state (every number in the HTML at once, every bar full, nothing hidden
// without JavaScript); this plays motion OVER them, once, as each comes into view, and then goes idle:
//   - stat tiles count up to the number already on the page ([data-hm-count] or .fv-tval);
//   - bars fill (.fv-ibar), part-to-whole status bars wipe in (.fv-seg), columns grow (.fv-col);
//   - anything else marked [data-hm] gets data-hm="wait" then "play" for its own CSS.
// Reduced motion and the low tier (CSS-only UI motion, counters show their number) leave the page as it is.
import {useEffect} from 'react';
import {prefersReduced, ease, DUR} from '@/lib/motion';
import {currentTier} from '@/lib/tier';
import {groupIndian} from '@/lib/format';

/** motion on this device? (no: reduced motion, the low tier) */
export function motionOn(): boolean {
  if (typeof window === 'undefined') return false;
  if (prefersReduced()) return false;
  try {
    return currentTier() !== 'low';
  } catch {
    return true;
  }
}

const NUM = /(\d[\d,]*(?:\.\d+)?)/g;
/** Count a number in an element's text up from zero, keeping the rest of the text; ends on the exact original. */
export function countUp(el: HTMLElement, ms: number = DUR.count) {
  if (el.dataset.hmDone) return;
  el.dataset.hmDone = '1';
  const text = el.textContent ?? '';
  const nums = text.match(NUM);
  // one number only ("4,032", "₹1,234 crore", "54%"); "2 yr 3 mo" and the like show as they are
  if (!nums || nums.length !== 1) return;
  const raw = nums[0];
  const value = Number(raw.replace(/,/g, ''));
  if (!Number.isFinite(value) || value < 2) return;
  const dec = raw.includes('.') ? raw.split('.')[1].length : 0;
  const at = text.indexOf(raw);
  const pre = text.slice(0, at), post = text.slice(at + raw.length);
  // a short figure keeps its width while it counts (tabular figures); a phrase ("108 national highway projects")
  // stays inline text, so it wraps as before
  const short = text.trim().length <= 14;
  if (short) {
    el.style.minWidth = el.getBoundingClientRect().width + 'px';
    if (getComputedStyle(el).display === 'inline') el.style.display = 'inline-block';
  }
  const t0 = performance.now();
  const step = (now: number) => {
    const k = Math.min(1, (now - t0) / ms);
    if (k >= 1) {
      el.textContent = text;
      if (short) el.style.minWidth = el.style.display = '';
      return;
    }
    el.textContent = pre + groupIndian(value * ease.outExpo(k), dec) + post;
    requestAnimationFrame(step);
  };
  el.textContent = pre + groupIndian(0, dec) + post;
  requestAnimationFrame(step);
}

/** Give each bar of a chart its place in the stagger (a CSS variable), once. */
function stagger(root: Element) {
  root.querySelectorAll<HTMLElement>('.fv-hrow, .fv-col, .hm-i').forEach((el, i) => el.style.setProperty('--hm-i', String(Math.min(i, 14))));
}

// tables: each row's bar on its own (a long table's lower rows play when they come into view)
const SELECT = '.fv-fig, .fv-status, .fv-tiles, .fv-barcell, [data-hm]';

/**
 * Plays the page's chart and counter motion once per element as it scrolls in. `scope`: the id of the part of the
 * page to watch (default: the whole <main>). Elements added later (a list that grows) are picked up too.
 */
export function HubMotion({scope, count}: {scope?: string; /** more elements whose one number counts up (e.g. the answer line's parts) */ count?: string}) {
  useEffect(() => {
    if (!motionOn()) return;
    const root = (scope ? document.getElementById(scope) : document.querySelector('main')) ?? document.body;
    const seen = new WeakSet<Element>();
    const play = (el: HTMLElement) => {
      el.dataset.hm = 'play';
      el.querySelectorAll<HTMLElement>('[data-hm-count], .fv-tval').forEach((n) => countUp(n));
      if (el.matches('[data-hm-count], .fv-tval') || (count && el.matches(count))) countUp(el);
      // back to the plain final state once the motion is over (no transitions left on the page)
      window.setTimeout(() => (el.dataset.hm = 'done'), 2200);
    };
    const io = new IntersectionObserver(
      (es) => {
        for (const e of es) {
          if (!e.isIntersecting) continue;
          io.unobserve(e.target);
          // a frame after "wait" so the transition has a start
          requestAnimationFrame(() => play(e.target as HTMLElement));
        }
      },
      {threshold: 0.18, rootMargin: '0px 0px -6% 0px'},
    );
    const adopt = () => {
      root.querySelectorAll<HTMLElement>(count ? SELECT + ', ' + count : SELECT).forEach((el) => {
        if (seen.has(el)) return;
        seen.add(el);
        if (el.dataset.hm === 'off') return;
        stagger(el);
        el.dataset.hm = 'wait';
        io.observe(el);
      });
    };
    adopt();
    // rows added later (a list that grows, a filter): adopted in the same task, before they are painted (a counter's
    // text changes add only text nodes and are skipped at once)
    const mo = new MutationObserver((recs) => {
      if (recs.some((r) => [...r.addedNodes].some((n) => n.nodeType === 1))) adopt();
    });
    mo.observe(root, {childList: true, subtree: true});
    return () => {
      io.disconnect();
      mo.disconnect();
    };
  }, [scope, count]);
  return null;
}
