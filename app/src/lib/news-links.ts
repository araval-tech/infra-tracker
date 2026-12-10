// Links inside a news article to our own pages (contract "news 2.1": article.links, made by the backend's
// news_links.py). The first occurrence of each link's text, in reading order (lede, key facts, then each section's
// paragraphs, bullets and table cells), as a whole word, once: the same rule as news_links.segments, so the site and
// the owner's review page link the same words. No node imports: client components may use it.
export type NewsLink = {text: string; href: string; kind: string; name: string};
export type Piece = {text: string; href: string | null};

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** A function that splits each text, called in reading order, into plain pieces and links. */
export function linker(links: NewsLink[] = []): (text: string) => Piece[] {
  const seen = new Set<string>();
  const pats = links.map((l) => ({l, re: new RegExp(`(?<![\\p{L}\\p{N}\\p{M}_&])${esc(l.text)}(?![\\p{L}\\p{N}\\p{M}_])`, 'u')}));
  return (text: string) => {
    const out: Piece[] = [];
    let rest = text ?? '';
    while (rest) {
      let best: {i: number; l: NewsLink} | null = null;
      for (const {l, re} of pats) {
        if (seen.has(l.text)) continue;
        const m = re.exec(rest);
        if (m && (!best || m.index < best.i || (m.index === best.i && l.text.length > best.l.text.length))) best = {i: m.index, l};
      }
      if (!best) {
        out.push({text: rest, href: null});
        break;
      }
      if (best.i) out.push({text: rest.slice(0, best.i), href: null});
      out.push({text: best.l.text, href: best.l.href});
      seen.add(best.l.text);
      rest = rest.slice(best.i + best.l.text.length);
    }
    return out;
  };
}
