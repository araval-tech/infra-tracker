'use client';
// A corridor's package list, filtered: "Not done" (the default: finished packages are folded away), "Late",
// "Being built", "All". Every row stays in the HTML (server-rendered children); the filter only sets data-filter on
// the wrapper and frame.css hides the rows that do not match (li.pk-done / .pk-late / .pk-building, and a group
// whose data-has lacks the filter). Without JavaScript every row is shown (the <noscript> rule below).
import {useState} from 'react';

export type PkgFilter = 'open' | 'late' | 'building' | 'all';

export function PackageFilter({chips, label, showDone, hideDone, children}: {chips: {key: PkgFilter; label: string; n: string}[]; label: string; showDone: string; hideDone: string; children: React.ReactNode}) {
  const [f, setF] = useState<PkgFilter>('open');
  return (
    <div className="f-pk" data-filter={f} data-slot="package-filter">
      <noscript>
        <style>{'.f-pk .f-rows > li{display:list-item!important}.f-pk .f-group{display:block!important}.f-pk-chips,.f-pk-done{display:none!important}'}</style>
      </noscript>
      <div className="chips f-pk-chips" role="group" aria-label={label}>
        {chips.map((c) => (
          <button key={c.key} type="button" className="chip-btn" data-filter-key={c.key} aria-pressed={f === c.key} onClick={() => setF(c.key)}>
            {c.label} <span className="count">{c.n}</span>
          </button>
        ))}
      </div>
      {children}
      <button type="button" className="more-btn f-pk-done" data-slot="show-done" aria-expanded={f === 'all'} onClick={() => setF(f === 'all' ? 'open' : 'all')}>
        {f === 'all' ? hideDone : showDone}
      </button>
    </div>
  );
}
