'use client';
import {useEffect} from 'react';

/** Opens a collapsed <details> when the page's hash points at it (a "see the event log" link). */
export function OpenOnHash({id, hash}: {id: string; hash: string}) {
  useEffect(() => {
    const open = () => {
      if (location.hash !== hash) return;
      const el = document.getElementById(id);
      if (el instanceof HTMLDetailsElement && !el.open) el.open = true;
    };
    open();
    addEventListener('hashchange', open);
    return () => removeEventListener('hashchange', open);
  }, [id, hash]);
  return null;
}
