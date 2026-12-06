'use client';
import {useState} from 'react';
import {useT} from '../i18n-client';
import {Chat, Link as LinkIcon, Check} from '../icons';
import {asset} from '@/lib/paths';
import {track} from '@/lib/analytics';

export function Share({text, path, ogPath}: {text: string; path: string; ogPath: string}) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  // `via` marks where a shared link came from (wa = the WhatsApp button, link = Copy link), so the site can count the
  // visits shared links bring (components/share-arrival.tsx -> POST /api/hit, a counter per day and page; read by
  // kch-analytics, "WhatsApp and shared links"). No cookie, no id: the same tag for everyone. Pages name their
  // canonical address, so search engines ignore the tag.
  const url = (via: 'wa' | 'link') => {
    const u = new URL(asset(path), location.href);
    u.searchParams.set('via', via);
    return u.href;
  };
  const copy = async () => {
    const u = url('link');
    try {
      await navigator.clipboard.writeText(u);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = u;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    track('share', {method: 'copy_link'});
    setCopied(true);
    setTimeout(() => setCopied(false), 2200);
  };
  return (
    <>
      <div className="share">
        <a
          className="btn primary"
          href={`https://wa.me/?text=${encodeURIComponent(text)}`}
          onClick={(e) => {
            e.currentTarget.href = `https://wa.me/?text=${encodeURIComponent(text + ' ' + url('wa'))}`;
            track('share', {method: 'whatsapp'});
          }}
          target="_blank"
          rel="noopener noreferrer"
        >
          <Chat />
          {t('project.share_whatsapp')}
        </a>
        <button type="button" className="btn" onClick={copy} aria-live="polite">
          {copied ? <Check /> : <LinkIcon />}
          {copied ? t('project.share_copied') : t('project.share_copy')}
        </button>
      </div>
      <div className="og-preview">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={asset(ogPath)} alt="" width={1200} height={630} loading="lazy" decoding="async" />
      </div>
    </>
  );
}
