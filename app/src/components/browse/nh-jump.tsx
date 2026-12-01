'use client';
// "Go to an NH number" on /highways/: type 48, land on /highways/nh-48/. Every NH with a project and every NH in
// MoRTH's list of national highways has a page; the chips below stay as plain links.
import {useId, useState} from 'react';
import {useT} from '../i18n-client';
import {withBase} from '../link';

export function NhJump({nhs}: {nhs: {nh: string; slug: string}[]}) {
  const t = useT();
  const id = useId();
  const [q, setQ] = useState('');
  const [miss, setMiss] = useState<string | null>(null);
  const go = (e: React.FormEvent) => {
    e.preventDefault();
    const want = q.trim().toUpperCase().replace(/^N\.?H\.?[\s-]*/, '').replace(/^NE[\s-]*/, 'NE').replace(/\s+/g, '');
    if (!want) return;
    const hit = nhs.find((x) => x.nh.toUpperCase() === want);
    if (hit) location.assign(withBase(t.href(`/highways/${hit.slug}/`)));
    else setMiss(want);
  };
  return (
    <form className="nh-jump" onSubmit={go} role="search" data-slot="nh-jump">
      <label htmlFor={id}>{t('browse.nh_go_label')}</label>
      <div className="nh-jump-row">
        <input id={id} className="select" type="text" inputMode="text" value={q} onChange={(e) => (setQ(e.target.value), setMiss(null))} placeholder={t('browse.nh_go_ph')} autoComplete="off" list={id + 'l'} enterKeyHint="go" />
        <datalist id={id + 'l'}>
          {nhs.map((x) => (
            <option key={x.slug} value={x.nh} />
          ))}
        </datalist>
        <button type="submit" className="chip-btn">
          {t('browse.nh_go')}
        </button>
      </div>
      {miss ? (
        <p className="f-small" role="status">
          {t('browse.nh_go_none', {n: miss})}
        </p>
      ) : null}
    </form>
  );
}
