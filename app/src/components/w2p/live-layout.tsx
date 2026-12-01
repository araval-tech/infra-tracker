// The living-map page layout for highway pages (wave 2; styles: ./w2p.css). Wide screens: the page's text in one
// column on the left and the shell's map held beside it (sticky, a card the height of the window), so the map stays
// in view while the reader goes down the page and rows on the left can light their lines on the right. Phones: the
// head first, the map as a band under it, then the rest. Without a map (no route published) one column.
// No hooks: server pages and the in-page language re-render use it alike.
import './w2p.css';

export function LiveLayout({kind, head, map, children}: {kind: string; head: React.ReactNode; map?: React.ReactNode | null; children: React.ReactNode}) {
  return (
    <div className="w2-live" data-w2={kind} data-nomap={map ? undefined : 'true'}>
      <div className="w2-head">{head}</div>
      {map ? <div className="w2-mapcol">{map}</div> : null}
      <div className="w2-body">{children}</div>
    </div>
  );
}
