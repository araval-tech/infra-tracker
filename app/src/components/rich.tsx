// A whole sentence with links or marked-up parts in it, from one string: "Write to us at {email}." The parts are
// passed as nodes and land wherever the language puts the placeholder (verb-final languages put a link mid-sentence),
// so no sentence is split around a link in code. Shared (server and client components).
import {Fragment, type ReactNode} from 'react';
import type {T} from '@/i18n';

/** `t(key, params)` with `nodes` put in place of their {placeholders}. */
export function rich(t: T, key: string, nodes: Record<string, ReactNode>, params?: Parameters<T>[1]): ReactNode {
  return place(t(key, params), nodes);
}

/** A filled string with {name} placeholders replaced by nodes; a node whose placeholder the string lacks is added at
 *  the end, so a translation that dropped one still shows it. */
export function place(s: string, nodes: Record<string, ReactNode>): ReactNode {
  const used = new Set<string>();
  const parts = s.split(/\{(\w+)\}/);
  const out: ReactNode[] = parts.map((p, i) => {
    if (i % 2 === 0) return p;
    if (!(p in nodes)) return `{${p}}`;
    used.add(p);
    return <Fragment key={i}>{nodes[p]}</Fragment>;
  });
  for (const k of Object.keys(nodes)) if (!used.has(k)) out.push(' ', <Fragment key={'+' + k}>{nodes[k]}</Fragment>);
  return <>{out}</>;
}
