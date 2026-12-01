'use client';
// "Tell us": a reader reports what they saw on a project, corridor, metro line or rail page. Asks for no name, phone
// or e-mail. Where it goes is set in one place, src/lib/tellus.ts (NEXT_PUBLIC_TELLUS_TARGET): POST JSON to
// /api/tellus (default), open the reader's e-mail app (mailto:), or no form at all. Contract: app/TELLUS.md.
import {useId, useRef, useState} from 'react';
import {useT} from '../i18n-client';
import {TELLUS_ID} from '../lang/report-link';
import {OpenOnHash} from '../open-on-hash';
import {codePoints, mailtoUrl, TELLUS_KINDS, tellusMode, TEXT_MAX, validLink, type TellusKind, type TellusMode, type TellusPayload} from '@/lib/tellus';
import {track} from '@/lib/analytics';
import styles from './tell-us.module.css';

type Props = {
  pageId: string;
  name: string;
  dataDate: string;
  /** start unfolded (the About page, where the form is the point of the section) */
  open?: boolean;
  /** no row of its own: the footer's "Report a mistake" (and the translation notice) open it, here on the page */
  tucked?: boolean;
};
type Sent = {kind: 'thanks'} | {kind: 'mail'; url: string};
type Err = 'kind' | 'since' | 'link' | 'text' | null;

export function TellUs(props: Props) {
  const mode = tellusMode();
  if (mode.kind === 'off') return null;
  return <TellUsForm {...props} mode={mode} />;
}

const clean = (s: string) => {
  let v = s.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, '').trim();
  const w = v as string & {toWellFormed?: () => string};
  if (typeof w.toWellFormed === 'function') v = w.toWellFormed();
  return v;
};

function TellUsForm({pageId, name, dataDate, mode, open, tucked}: Props & {mode: Exclude<TellusMode, {kind: 'off'}>}) {
  const t = useT();
  const id = useId();
  // the language's month names (English when its file lacks them)
  const months = (t.raw('locale.months') as string[] | undefined) ?? [];
  const lastYear = Number(dataDate.slice(0, 4)) || new Date().getFullYear();
  const years = Array.from({length: 16}, (_, i) => String(lastYear - i));
  const [kind, setKind] = useState<TellusKind | ''>('');
  const [month, setMonth] = useState('');
  const [year, setYear] = useState('');
  const [link, setLink] = useState('');
  const [text, setText] = useState('');
  const [err, setErr] = useState<Err>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<Sent | null>(null);
  const statusRef = useRef<HTMLParagraphElement>(null);
  const doneRef = useRef<HTMLDivElement>(null);
  const firstKind = useRef<HTMLInputElement>(null);
  const linkRef = useRef<HTMLInputElement>(null);
  const monthRef = useRef<HTMLSelectElement>(null);

  const fail = (e: Err, msg: string) => {
    setErr(e);
    setStatus(msg);
    setTimeout(() => (e === 'kind' ? firstKind.current : e === 'link' ? linkRef.current : e === 'since' ? monthRef.current : statusRef.current)?.focus(), 0);
  };
  const reset = () => {
    setKind('');
    setMonth('');
    setYear('');
    setLink('');
    setText('');
    setErr(null);
    setStatus(null);
    setSent(null);
  };

  const submit = async (ev: React.FormEvent) => {
    ev.preventDefault();
    if (busy) return;
    if (!kind) return fail('kind', t('tellus.need_kind'));
    if (!!month !== !!year) return fail('since', t('tellus.since_both'));
    const l = link.trim();
    if (l && !validLink(l)) return fail('link', t('tellus.link_bad'));
    const body = clean(text);
    if (codePoints(body) > TEXT_MAX) return fail('text', t('tellus.text_hint'));
    const payload: TellusPayload = {
      page_id: pageId,
      // a page shown in another language in place (a long-tail page: the address stays English) says which, so a
      // correction can be traced to the words the reader saw; a translated page's own address already says it
      page_url: location.pathname + (t.locale !== 'en' && !location.pathname.startsWith(`/${t.locale}/`) ? `?lang=${t.locale}` : ''),
      kind,
      since: month && year ? `${year}-${month}` : null,
      link: l || null,
      text: body,
      data_date: dataDate,
    };
    setErr(null);
    if (mode.kind === 'mailto') {
      const url = mailtoUrl(mode.address, t('tellus.mail_subject', {name}), payload, t('tellus.kind.' + kind), location.href);
      setSent({kind: 'mail', url});
      track('tellus_submit');
      setStatus(null);
      window.location.href = url;
      setTimeout(() => doneRef.current?.focus(), 0);
      return;
    }
    setBusy(true);
    setStatus(t('tellus.sending'));
    try {
      const res = await fetch(mode.url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload), credentials: 'same-origin'});
      if (res.status === 201) {
        setSent({kind: 'thanks'});
        track('tellus_submit');
        setStatus(null);
        setTimeout(() => doneRef.current?.focus(), 0);
      } else if (res.status === 429) fail(null, t('tellus.retry_rate'));
      else if (res.status === 400) {
        const field = await res
          .json()
          .then((j: {error?: string}) => j?.error ?? '')
          .catch(() => '');
        if (field === 'kind') fail('kind', t('tellus.need_kind'));
        else if (field === 'since') fail('since', t('tellus.since_both'));
        else if (field === 'link') fail('link', t('tellus.link_bad'));
        else if (field === 'text') fail('text', t('tellus.text_hint'));
        else fail(null, t('tellus.retry_error'));
      } else fail(null, t('tellus.retry_error'));
    } catch {
      fail(null, t('tellus.retry_error'));
    } finally {
      setBusy(false);
    }
  };

  const n = codePoints(text);
  return (
    <details className={`sec ev-fold`} id={TELLUS_ID} data-tellus={mode.kind} data-tucked={tucked || undefined} open={open || undefined}>
      {tucked ? <OpenOnHash id={TELLUS_ID} hash={'#' + TELLUS_ID} /> : null}
      <summary>
        <h2>{t('tellus.summary')}</h2>
      </summary>
      {sent ? (
        <div className={styles.done} ref={doneRef} tabIndex={-1} role="status" data-tellus-done={sent.kind}>
          {sent.kind === 'thanks' ? (
            <p className={styles.status}>{t('tellus.thanks')}</p>
          ) : (
            <>
              <p className={styles.status}>{t('tellus.mail_opened')}</p>
              <a href={sent.url} data-mailto>
                {t('tellus.mail_again')}
              </a>
            </>
          )}
          <button type="button" className={styles.again} onClick={reset}>
            {t('tellus.another')}
          </button>
        </div>
      ) : (
        <form className={styles.form} onSubmit={submit} noValidate>
          <fieldset className={styles.group} aria-describedby={err === 'kind' ? `${id}-st` : undefined}>
            <legend className={styles.legend}>{t('tellus.what')}</legend>
            <div className={styles.choices}>
              {TELLUS_KINDS.map((k, i) => (
                <label key={k} className={styles.choice}>
                  <input ref={i === 0 ? firstKind : undefined} type="radio" name={`${id}-kind`} value={k} checked={kind === k} onChange={() => (setKind(k), err === 'kind' && (setErr(null), setStatus(null)))} />
                  {t('tellus.kind.' + k)}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset className={styles.group}>
            <legend className={styles.legend}>
              {t('tellus.since')} <span className={styles.opt}>({t('tellus.optional')})</span>
            </legend>
            <div className={styles.since}>
              <select ref={monthRef} className={`${styles.select} ${err === 'since' ? styles.invalid : ''}`} aria-label={t('tellus.month')} value={month} onChange={(e) => setMonth(e.target.value)} aria-invalid={err === 'since' || undefined}>
                <option value="">{t('tellus.month')}</option>
                {months.map((m, i) => (
                  <option key={m} value={String(i + 1).padStart(2, '0')}>
                    {m}
                  </option>
                ))}
              </select>
              <select className={`${styles.select} ${err === 'since' ? styles.invalid : ''}`} aria-label={t('tellus.year')} value={year} onChange={(e) => setYear(e.target.value)} aria-invalid={err === 'since' || undefined}>
                <option value="">{t('tellus.year')}</option>
                {years.map((y) => (
                  <option key={y} value={y}>
                    {y}
                  </option>
                ))}
              </select>
            </div>
          </fieldset>
          <div className={styles.group}>
            <label className={styles.label} htmlFor={`${id}-link`}>
              {t('tellus.link')} <span className={styles.opt}>({t('tellus.optional')})</span>
            </label>
            <input ref={linkRef} id={`${id}-link`} className={`${styles.input} ${err === 'link' ? styles.invalid : ''}`} type="url" inputMode="url" autoComplete="off" placeholder="https://" maxLength={500} value={link} onChange={(e) => setLink(e.target.value)} aria-describedby={`${id}-link-hint`} aria-invalid={err === 'link' || undefined} />
            <p id={`${id}-link-hint`} className={styles.hint}>
              {t('tellus.link_hint')}
            </p>
          </div>
          <div className={styles.group}>
            <label className={styles.label} htmlFor={`${id}-text`}>
              {t('tellus.text')} <span className={styles.opt}>({t('tellus.optional')})</span>
            </label>
            <textarea id={`${id}-text`} className={`${styles.textarea} ${err === 'text' ? styles.invalid : ''}`} rows={4} maxLength={TEXT_MAX} autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} aria-describedby={`${id}-text-hint ${id}-count`} aria-invalid={err === 'text' || undefined} />
            <p id={`${id}-text-hint`} className={styles.hint}>
              {t('tellus.text_hint')}
            </p>
            <p id={`${id}-count`} className={styles.count}>
              {t('tellus.count', {n, max: TEXT_MAX})}
            </p>
          </div>
          <p className={styles.check}>
            {t('tellus.check')}
          </p>
          <div className={styles.actions}>
            <button type="submit" className="btn primary" disabled={busy} aria-describedby={`${id}-note`}>
              {busy ? t('tellus.sending') : mode.kind === 'mailto' ? t('tellus.send_mail') : t('tellus.send')}
            </button>
            <p id={`${id}-note`} className={styles.note}>
              {mode.kind === 'mailto' ? t('tellus.mail_note') : t('tellus.post_note')}
            </p>
          </div>
          <p id={`${id}-st`} ref={statusRef} className={err || status !== t('tellus.sending') ? styles.error : styles.status} role="status" aria-live="polite" tabIndex={-1}>
            {status}
          </p>
        </form>
      )}
    </details>
  );
}
