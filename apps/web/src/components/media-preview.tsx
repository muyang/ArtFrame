'use client';
import {Artwork} from '@/lib/api';
export default function MediaPreview({artwork,controls=false,fit='cover'}:{artwork:Artwork;controls?:boolean;fit?:'cover'|'contain'}) {
  return artwork.media_type==='video'?<video src={artwork.image_url} muted playsInline preload="metadata" controls={controls} style={{objectFit:fit}} aria-label={artwork.title_en}/>:<img src={artwork.image_url} alt={artwork.title_zh} style={{objectFit:fit}}/>;
}
