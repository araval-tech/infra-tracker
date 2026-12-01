'use client';
import {useEffect, useRef, useState} from 'react';

/**
 * Content is visible by default (server HTML, no-JS, screenshots). Only when the element starts below the fold
 * do we hide it (off screen, unseen) and reveal it as it scrolls in. Reduced motion: never hidden.
 */
export function useReveal<E extends Element>(reduced: boolean, amount = 0.25) {
  const ref = useRef<E>(null);
  const [state, setState] = useState<'show' | 'hidden'>('show');
  useEffect(() => {
    const el = ref.current;
    if (!el || reduced) return;
    const r = el.getBoundingClientRect();
    if (r.top < innerHeight * 0.92) return; // already on screen: leave it be
    setState('hidden');
    const io = new IntersectionObserver(
      (es) => {
        if (es.some((e) => e.isIntersecting)) {
          setState('show');
          io.disconnect();
        }
      },
      {threshold: amount},
    );
    io.observe(el);
    return () => io.disconnect();
  }, [reduced, amount]);
  return [ref, state] as const;
}
