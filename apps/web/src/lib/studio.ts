export type Layout = 'landscape' | 'portrait' | 'square';
export type Design = {
  schema_version: 1; source: string | null; layout: Layout; template: 'gallery' | 'caption' | 'fullBleed';
  brightness: number; contrast: number; saturation: number; crop: number; crop_y: number; zoom: number;
  headline: string; subtitle: string; background: string; alignment: 'left' | 'center' | 'right';
  show_headline: boolean; show_subtitle: boolean; category: string;
};
export type Project = {id: string; name: string; document: Design; version: number; updated_at: number};
export const studioSizes = {landscape: [1920, 1080], portrait: [1080, 1920], square: [1600, 1600]} as const;
export const appearance: Pick<Design, 'template' | 'brightness' | 'contrast' | 'saturation' | 'crop' | 'crop_y' | 'zoom' | 'headline' | 'subtitle' | 'background' | 'alignment' | 'show_headline' | 'show_subtitle'> = {
  template: 'gallery', brightness: 100, contrast: 100, saturation: 100, crop: 0, crop_y: 0, zoom: 100,
  headline: '', subtitle: '', background: '#f4f1e8', alignment: 'left', show_headline: true, show_subtitle: true,
};
export function newDesign(source: string | null = null): Design {
  return {schema_version: 1, source, layout: 'landscape', ...appearance, category: 'illustration'};
}

function wrap(ctx: CanvasRenderingContext2D, text: string, width: number, maxLines: number) {
  const lines: string[] = [];
  let line = '';
  for (const character of text) {
    if (!line || ctx.measureText(line + character).width <= width) {
      line += character;
      continue;
    }
    lines.push(line);
    if (lines.length === maxLines) return [...lines.slice(0, -1), `${line.slice(0, -1)}…`];
    line = character;
  }
  if (line) lines.push(line);
  return lines;
}

export function renderDesign(canvas: HTMLCanvasElement, image: HTMLImageElement, design: Design, density = 1) {
  const [width, height] = studioSizes[design.layout];
  canvas.width = width * density;
  canvas.height = height * density;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('export_failed');
  ctx.scale(density, density);
  ctx.fillStyle = design.background;
  ctx.fillRect(0, 0, width, height);
  const pad = design.template === 'fullBleed' ? 0 : Math.min(width, height) * 0.075;
  const caption = design.template === 'caption' ? height * 0.21 : 0;
  const w = width - 2 * pad, h = height - 2 * pad - caption;
  const scale = Math.max(w / image.naturalWidth, h / image.naturalHeight) * design.zoom / 100;
  const dw = image.naturalWidth * scale, dh = image.naturalHeight * scale;
  ctx.save();
  ctx.beginPath();
  ctx.rect(pad, pad, w, h);
  ctx.clip();
  ctx.filter = `brightness(${design.brightness}%) contrast(${design.contrast}%) saturate(${design.saturation}%)`;
  ctx.drawImage(image, pad + (w - dw) * (design.crop + 100) / 200, pad + (h - dh) * (design.crop_y + 100) / 200, dw, dh);
  ctx.restore();

  const headline = design.show_headline ? design.headline.trim() : '';
  const subtitle = design.show_subtitle ? design.subtitle.trim() : '';
  if (!headline && !subtitle) return;
  const inset = pad || width * 0.06;
  const textWidth = width - 2 * inset;
  const overlay = design.template !== 'caption';
  if (overlay) {
    const gradient = ctx.createLinearGradient(0, height * 0.58, 0, height);
    gradient.addColorStop(0, 'transparent');
    gradient.addColorStop(1, '#000b');
    ctx.fillStyle = gradient;
    ctx.fillRect(0, height * 0.58, width, height * 0.42);
  }
  ctx.fillStyle = overlay ? '#fff' : '#253b31';
  ctx.textBaseline = 'top';
  ctx.textAlign = design.alignment;
  const x = design.alignment === 'center' ? width / 2 : design.alignment === 'right' ? width - inset : inset;
  const size = Math.round(Math.min(width, height) * 0.044);
  ctx.font = `500 ${size}px system-ui, "PingFang SC", sans-serif`;
  const titleLines = wrap(ctx, headline, textWidth, 2);
  const lineHeight = size * 1.22;
  const subtitleHeight = subtitle ? size * 0.8 : 0;
  const bottom = overlay ? height * 0.94 : height - pad;
  const block = titleLines.length * lineHeight + subtitleHeight;
  let y = overlay ? bottom - block : bottom - (caption + block) / 2;
  for (const line of titleLines) {
    ctx.fillText(line, x, y);
    y += lineHeight;
  }
  ctx.globalAlpha = 0.78;
  ctx.font = `${Math.round(size * 0.53)}px system-ui, "PingFang SC", sans-serif`;
  const [credit] = wrap(ctx, subtitle, textWidth, 1);
  if (credit) ctx.fillText(credit, x, y + size * 0.11);
  ctx.globalAlpha = 1;
}
