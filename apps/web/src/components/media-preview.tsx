'use client';
import {Play} from 'lucide-react';
import {Artwork, mediaUrl} from '@/lib/api';
/** A work in a list. A shared moving work has no web preview (frames play the original): a placard in its colour stands in. */
export default function MediaPreview({artwork, controls = false, fit = 'cover'}: {artwork: Artwork; controls?: boolean; fit?: 'cover' | 'contain'}) {
  if (!artwork.image_url) return <span className="g-motion media-placard" style={artwork.color ? {background: artwork.color} : undefined} role="img" aria-label={artwork.title_en}><Play size={20}/></span>;
  return artwork.media_type === 'video'
    ? <video src={mediaUrl(artwork.image_url)} muted playsInline preload="metadata" controls={controls} style={{objectFit: fit}} aria-label={artwork.title_en}/>
    : <img src={mediaUrl(artwork.image_url)} alt={artwork.title_zh} style={{objectFit: fit}}/>;
}
