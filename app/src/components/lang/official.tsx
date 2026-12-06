// The official English name beside a name shown in another language (data contract 2.36): readers match the name
// against official documents, which use the English one. Nothing on English pages, nor when the name has no
// translation. Plain, no hooks: server and client components use it alike.
import type {T} from '@/i18n';

/** `<span lang="en">Official name</span>` under (or beside) a translated name; `block` puts it on its own line. */
export function Official({t, name, block = false, className}: {t: T; name: string | null | undefined; block?: boolean; className?: string}) {
  const o = t.official(name);
  if (!o) return null;
  return (
    <span className={['f-official', block ? 'is-block' : null, className].filter(Boolean).join(' ')} lang="en" dir="ltr" data-slot="official-name">
      {o}
    </span>
  );
}

/** A list row's name (`.b-name`) in the page's language, with the official English name on a small line under it
 *  when it is translated (`.b-official`). `shown`: the text to show when the row prints something else than the
 *  name itself (a short title); the official line still names `name`. */
export function BName({t, name, shown}: {t: T; name: string; shown?: string}) {
  const o = t.official(name);
  return (
    <>
      <span className="b-name">{shown ?? t.named(name)}</span>
      {o ? (
        <span className="b-official" lang="en" dir="ltr" data-slot="official-name">
          {o}
        </span>
      ) : null}
    </>
  );
}
