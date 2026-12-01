'use client';
// The key-fact tiles (KeyFacts, ./frame.tsx): each tile's one number counts up once as it comes into view, over the
// number already in the HTML (it ends on the exact text). Dates, years and figures with two numbers stay as they are;
// reduced motion and the low tier leave every tile still. Idle once each tile has played.
import {useEffect} from 'react';
import {countUp, motionOn} from '../hubs/hub-motion';

const YEARISH = /(?:^|[^\d,.])(?:1[89]|20|21)\d\d(?![\d,])/;

export function FactsCount() {
  useEffect(() => {
    if (!motionOn()) return;
    const els = [...document.querySelectorAll<HTMLElement>('.f-facts[data-count] .f-val:not(.is-none)')].filter((e) => !e.dataset.hmDone && !e.dataset.fcWait && !YEARISH.test(e.textContent ?? ''));
    if (!els.length) return;
    const io = new IntersectionObserver(
      (es) => {
        for (const e of es) {
          if (!e.isIntersecting) continue;
          io.unobserve(e.target);
          countUp(e.target as HTMLElement);
        }
      },
      {threshold: 0.6},
    );
    for (const e of els) {
      e.dataset.fcWait = '1';
      io.observe(e);
    }
    return () => io.disconnect();
  }, []);
  return null;
}
