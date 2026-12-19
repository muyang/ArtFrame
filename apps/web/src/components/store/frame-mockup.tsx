'use client';
/** A frame (or a wall of frames) drawn in CSS with art from the showcase inside: products need no photos. */
import {mediaUrl} from '@/lib/api';
import type {Product, ShowcaseItem} from './store-data';

export default function FrameMockup({product, works, offset = 0, size = 'large'}: {
  product: Pick<Product, 'aspect' | 'orientation' | 'panels' | 'finish'>; works: ShowcaseItem[]; offset?: number; size?: 'large' | 'small';
}) {
  const [a, b] = product.aspect.split(':').map(Number);
  const [w, h] = product.orientation === 'portrait' ? [b, a] : [a, b];
  const panels = Math.max(1, Math.min(16, product.panels));
  const columns = panels === 1 ? 1 : panels <= 3 ? panels : Math.ceil(Math.sqrt(panels));
  const rows = Math.ceil(panels / columns);
  // The wall is as wide as fits: at most 75% (one frame) or 86% (several) of the width, and about 85% of the 4:3 stage's height.
  const width = Math.min(panels === 1 ? 0.75 : 0.86, 0.53 * (columns * w) / (rows * h));
  return <div className={`mockup mockup-${size} finish-${product.finish}`} aria-hidden>
    <div className="mockup-wall" style={{gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`, width: `${(width * 100).toFixed(1)}%`}}>
      {Array.from({length: panels}, (_, i) => {
        const work = works.length ? works[(offset + i) % works.length] : null;
        return <div key={i} className="mockup-frame" style={{aspectRatio: `${w} / ${h}`}}>
          <div className="mockup-screen" style={{background: work?.color || '#2b3330'}}>
            {work && <img src={mediaUrl(work.image)} alt="" loading="lazy"/>}
          </div>
        </div>;
      })}
    </div>
  </div>;
}
