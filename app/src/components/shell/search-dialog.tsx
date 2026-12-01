'use client';
// The site search in a dialog, opened from the top bar (components/shell/bar.tsx) on every page but home (home has
// the box on the page). The same search box as the home page (components/search/search-box.tsx): a place opens the
// home map on it; a project, corridor, metro line or rail project opens its panel over the map on a page with the
// living map, else its own page. A modal <dialog>: focus stays inside, Escape and a tap outside close it.
import {useEffect, useId, useRef} from 'react';
import {useT} from '../i18n-client';
import {SearchBox} from '../search/search-box';
import {useShell} from './map-shell';
import {withBase} from '../link';
import {Close} from '../icons';

export function SearchDialog({onClose}: {onClose: () => void}) {
  const t = useT();
  const shell = useShell();
  const id = useId();
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (!d.open) d.showModal();
    d.querySelector<HTMLInputElement>('input[type="search"]')?.focus();
  }, []);
  const close = () => ref.current?.close();
  return (
    <dialog
      ref={ref}
      className="search-dlg"
      aria-labelledby={id}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
      onKeyDownCapture={(e) => {
        // Escape closes the suggestions first (the search box), then the dialog; never just clears the field
        if (e.key !== 'Escape' || ref.current?.querySelector('.suggest')) return;
        e.preventDefault();
        close();
      }}
    >
      <div className="sd-in">
        <div className="sd-head">
          <h2 id={id} className="sd-title">
            {t('w2s.search.title')}
          </h2>
          <button type="button" className="bar-btn sd-close" onClick={close}>
            <Close />
            <span className="sr-only">{t('w2s.search.close')}</span>
          </button>
        </div>
        <SearchBox
          onPlace={(p) => location.assign(withBase(t.href('/?place=' + encodeURIComponent(p.t + ':' + p.n))))}
          onItem={(target) => {
            // in place only where the page has the living map to show it on
            if (!shell || !document.querySelector('.map-slot')) return false;
            close();
            shell.panel.open(target, {page: 1});
            return true;
          }}
        />
      </div>
    </dialog>
  );
}
