'use client';
// When a page's motion piece plays (docs/redesign/motion.md): never on the low tier or under reduced motion (the
// final state is in the HTML), once when it scrolls into view from below the fold, and again on "Replay". A piece
// that is already on screen at load stays at rest (nothing jumps back to replay itself while being read); its Replay
// button plays it.
import {useCallback, useEffect, useRef, useState} from 'react';
import {prefersReduced} from '@/lib/motion';
import {currentTier} from '@/lib/tier';

export type PlayState = 'static' | 'armed' | 'play';

export function motionAllowed(): boolean {
  if (typeof window === 'undefined') return false;
  return !prefersReduced() && (document.documentElement.dataset.tier ?? currentTier()) !== 'low';
}

export function useOnceInView<E extends HTMLElement>(opts: {auto?: boolean; threshold?: number} = {}) {
  const ref = useRef<E | null>(null);
  const [state, setState] = useState<PlayState>('static');
  const [run, setRun] = useState(0);
  const [allowed, setAllowed] = useState(false);
  useEffect(() => {
    const ok = motionAllowed();
    setAllowed(ok);
    const el = ref.current;
    if (!ok || !el || opts.auto === false) return;
    const r = el.getBoundingClientRect();
    if (r.top < innerHeight * 0.92) return; // already in view: stays at rest
    setState('armed');
    const io = new IntersectionObserver(
      (es) => {
        if (es.some((e) => e.isIntersecting)) {
          io.disconnect();
          setState('play');
          setRun((n) => n + 1);
        }
      },
      {threshold: opts.threshold ?? 0.35},
    );
    io.observe(el);
    return () => io.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const replay = useCallback(() => {
    if (!motionAllowed()) return;
    setState('play');
    setRun((n) => n + 1);
  }, []);
  return {ref, state, run, replay, allowed};
}
