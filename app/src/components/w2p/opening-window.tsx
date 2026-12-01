'use client';
// The highways hub's Opening window (docs/redesign/infra-wireframes.html #4): what is due soon, what actually opened,
// and what has no date, one tab each, and the map beside lights the tab's projects (a row lights its own line).
// A published target is never shown as an opening: "Due" rows say "target only (NHAI's scheduled date)"; "Opened"
// rows are verified openings (the evidence gate's lead) with their source; "No date" says that is not a delay.
// Every row is in the HTML (plain links); without JavaScript all three lists show.
import {useEffect, useMemo, useState} from 'react';
import {useT} from '../i18n-client';
import Link from '../link';
import {MapSlot, useMapIntent} from '../shell/map-shell';
import {useMapPick} from '../project/overlay-map';
import {StatusIcon} from '../icons';
import {SrcLinks} from '../evidence';
import type {Src} from '@/lib/model-extra';
import type {StatusKey} from '@/lib/status';
import {projectHref} from '@/lib/paths';

export type WindowRow = {id: string; title: string; where: string | null; when: string | null; note: string | null; late?: boolean; s: StatusKey; src: Src[]};
type Tab = 'due' | 'opened' | 'undated';
const SHOW = 8;

// the hub's map and the tabs talk through this (one hub per page)
let lightBus: ((ids: string[] | null, hover: string | null) => void) | null = null;
// the last request, for a map that mounts after the tabs (it is made only once the page knows the screen is wide)
let lastLight: [string[] | null, string | null] = [null, null];

export function OpeningWindow({tabs, title, lede, label}: {tabs: {key: Tab; label: string; n: number; note: string; rows: WindowRow[]; more: string}[]; title: string; lede: string; label: string}) {
  const first = tabs.find((x) => x.rows.length)?.key ?? 'due';
  const [tab, setTab] = useState<Tab>(first);
  const [hover, setHoverNow] = useState<string | null>(null);
  // rows light their line on the next frame and only on a change (never a state update inside a commit's blur)
  const hov = useMemo(() => {
    let want: string | null = null;
    let raf = 0;
    return (id: string | null) => {
      if (id === want) return;
      want = id;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => setHoverNow(want));
    };
  }, []);
  const ids = useMemo(() => tabs.find((x) => x.key === tab)?.rows.map((r) => r.id) ?? [], [tabs, tab]);
  useEffect(() => {
    lastLight = [ids, hover];
    lightBus?.(ids, hover);
  }, [ids, hover]);
  return (
    <section className="f-sec w2-window" aria-labelledby="s-window" data-slot="opening-window" data-tab={tab}>
      <p className="lm-tag">{label}</p>
      <h2 id="s-window">{title}</h2>
      <p className="w2-lede">{lede}</p>
      <noscript>
        <style>{'.w2-window .w2-win-panel{display:block!important}.w2-win-tabs{display:none!important}'}</style>
      </noscript>
      <div className="w2-win-tabs chips" role="group" aria-label={title}>
        {tabs.map((x) => (
          <button key={x.key} type="button" className="chip-btn" aria-pressed={tab === x.key} data-k={x.key} onClick={() => setTab(x.key)}>
            {x.label} <span className="count">{x.n}</span>
          </button>
        ))}
      </div>
      {tabs.map((x) => (
        <div key={x.key} className="w2-win-panel" data-k={x.key} hidden={tab !== x.key ? true : undefined}>
          <p className="w2-win-note">
            <span className="lm-tag">{x.label}</span> {x.note}
          </p>
          {x.rows.length ? (
            <>
              <ol className="w2-win-rows">
                {x.rows.slice(0, SHOW).map((r) => (
                  <Row key={r.id} r={r} kind={x.key} onHover={hov} />
                ))}
              </ol>
              {x.rows.length > SHOW ? (
                <details className="fold-line w2-win-more">
                  <summary>{x.more}</summary>
                  <ol className="w2-win-rows">
                    {x.rows.slice(SHOW).map((r) => (
                      <Row key={r.id} r={r} kind={x.key} onHover={hov} />
                    ))}
                  </ol>
                </details>
              ) : null}
            </>
          ) : (
            <p className="w2-win-none">—</p>
          )}
        </div>
      ))}
    </section>
  );
}

function Row({r, kind, onHover}: {r: WindowRow; kind: Tab; onHover: (id: string | null) => void}) {
  const t = useT();
  return (
    <li className="w2-win-row" data-k={kind} onMouseEnter={() => onHover(r.id)} onMouseLeave={() => onHover(null)} onFocus={() => onHover(r.id)} onBlur={() => onHover(null)}>
      <span className="w2-win-when" data-k={kind}>
        {kind === 'opened' ? <StatusIcon s="completed" className="w2-win-icon" /> : kind === 'due' ? <i className="w2-win-target" aria-hidden="true" /> : <StatusIcon s="unknown" className="w2-win-icon" />}
        <b>{r.when ?? t('frame.note.no_date')}</b>
      </span>
      <span className="w2-win-main">
        <Link prefetch={false} href={projectHref(r.id)} className="w2-win-name">
          {r.title}
        </Link>
        <span className="w2-win-meta">
          {r.where ? <span>{r.where}</span> : null}
          {r.note ? <span className={r.late ? 'w2-win-late' : undefined}>{r.note}</span> : null}
          {r.src.length ? <SrcLinks sources={r.src} t={t} max={1} /> : null}
        </span>
      </span>
    </li>
  );
}

/** The hub's map: India, every highway, the open tab's projects lit. Wide screens only: on a phone all of India
 *  is a few centimetres across and the lists are what people came for, so no map is made there. */
export function HubLive({name}: {name: string}) {
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const mq = matchMedia('(min-width: 1024px)');
    const on = () => setWide(mq.matches);
    on();
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  return wide ? <HubMap name={name} /> : null;
}
function HubMap({name}: {name: string}) {
  const t = useT();
  const pick = useMapPick(t);
  const [lit, setLit] = useState<string[] | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  useEffect(() => {
    lightBus = (ids, h) => {
      setLit(ids);
      setHover(h);
    };
    lightBus(...lastLight);
    return () => {
      lightBus = null;
    };
  }, []);
  useMapIntent({
    camera: 'india',
    highlight: lit,
    layers: {highways: true, metro: false, rail: false, fast: false, state: false},
    approx: 'hide',
    opening: 'none',
    map: {variant: 'project', hoverId: hover, ariaLabel: t('list.label', {label: t('project.on_map'), text: name}), popup: pick.popup, picked: pick.picked, ...pick.handlers},
  });
  return <MapSlot className="proj-map w2-map" />;
}
