// The drawn picture of a highway package, a highway corridor or a rail project (backend route_pictures.py, contract
// 2.44): the work in its colour over towns, roads, rivers and railways, in the metro pictures' style. A WebP in the
// data (data/projects/<id>.webp, data/rail/projects/<id>.webp; its own bundle, scripts/publish-data.sh); tap to open it
// full size (names are small at phone width).
import type {T} from '@/i18n';
import {asset} from '@/lib/paths';
import {Section} from '@/components/frame/frame';
import type {RoutePic} from '@/lib/model';
import './route-picture.css';

export function RoutePicture({pic, name, t}: {pic: RoutePic | null | undefined; name: string; t: T}) {
  if (!pic) return null;
  const href = asset(pic.src);
  return (
    <Section id="s-picture" title={t('picture.title')} className="rp-sec">
      <figure className="rp-fig" data-slot="route-picture" data-basis={pic.basis}>
        <a href={href} target="_blank" rel="noopener" className="rp-img">
          <img src={href} alt={t('picture.alt', {name})} width={pic.w} height={pic.h} loading="lazy" decoding="async" />
        </a>
        <figcaption>
          {t.has('picture.caption.' + pic.basis) ? t('picture.caption.' + pic.basis) : null}{' '}
          <a href={href} target="_blank" rel="noopener">
            {t('picture.open')}
          </a>
        </figcaption>
      </figure>
    </Section>
  );
}
