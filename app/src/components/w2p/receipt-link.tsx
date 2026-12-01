'use client';
// The receipts' two small client parts: "Copy link" (the page's address with the change's anchor; shown only where the
// clipboard can be written) and opening the fold that holds the receipt a link points to.
import {useEffect, useState} from 'react';
import {useT} from '../i18n-client';
import {Link as LinkIcon, Check} from '../icons';

export function CopyLink({id}: {id: string}) {
  const t = useT();
  const [ok, setOk] = useState(false);
  const [done, setDone] = useState(false);
  useEffect(() => setOk(typeof navigator !== 'undefined' && !!navigator.clipboard?.writeText && window.isSecureContext), []);
  if (!ok) return null;
  return (
    <button
      type="button"
      className="w2-copy"
      onClick={() => {
        const u = new URL(location.href);
        u.hash = id;
        navigator.clipboard.writeText(u.toString()).then(
          () => {
            setDone(true);
            setTimeout(() => setDone(false), 1800);
          },
          () => {},
        );
      }}
    >
      {done ? <Check /> : <LinkIcon />}
      <span aria-live="polite">{done ? t('w2p.rcpt.copied') : t('w2p.rcpt.copy')}</span>
    </button>
  );
}

/** A link to #chg-…: open the fold that holds it, then bring it into view (the :target style marks it). */
export function OpenTarget({prefix}: {prefix: string}) {
  useEffect(() => {
    const go = () => {
      const id = decodeURIComponent(location.hash.slice(1));
      if (!id.startsWith(prefix)) return;
      const el = document.getElementById(id);
      if (!el) return;
      let d = el.parentElement?.closest('details');
      let opened = false;
      while (d) {
        if (!d.open) (d.open = true), (opened = true);
        d = d.parentElement?.closest('details') ?? null;
      }
      if (opened) requestAnimationFrame(() => el.scrollIntoView({block: 'start'}));
    };
    go();
    addEventListener('hashchange', go);
    return () => removeEventListener('hashchange', go);
  }, [prefix]);
  return null;
}
