'use client';
// "Report a mistake" (the footer) and the machine notice's "Tell us about a mistake": the Tell-us form on this page
// when it has one (opened and scrolled to), else the About page's form in this language.
import {useEffect, useState} from 'react';
import {withBase} from '../link';

export const TELLUS_ID = 'tellus-form';

export function ReportLink({fallback, slot = 'mt-report', children}: {fallback: string; slot?: string; children: React.ReactNode}) {
  const [here, setHere] = useState(false);
  useEffect(() => setHere(!!document.getElementById(TELLUS_ID)), []);
  return (
    <a
      href={here ? '#' + TELLUS_ID : withBase(fallback)}
      data-slot={slot}
      onClick={() => {
        const d = document.getElementById(TELLUS_ID);
        if (d instanceof HTMLDetailsElement) d.open = true;
      }}
    >
      {children}
    </a>
  );
}
