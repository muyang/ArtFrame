/**
 * The homepage "art galaxy": a slowly turning spiral of stars, nebulae and framed artworks, drawn on a 2D canvas
 * through a perspective camera. Framework-free: the landing page creates one, feeds it works and listens for
 * hover and focus. Drag (or swipe) to orbit, scroll (or pinch) to zoom, click a work to fly to it, Esc to return.
 */

export type GalaxyWork = {id: string; title: string; creator: string; category: string; color: string; image: string; width: number; height: number};
type Vec = {x: number; y: number; z: number};
type Card = {
  work: GalaxyWork; home: Vec; size: number; phase: number; aspect: number;
  sprite: HTMLCanvasElement | null; glow: HTMLCanvasElement; alpha: number; lift: number;
  depth: number; sx: number; sy: number; sw: number; sh: number; fade: number; shown: boolean;
};
/** `scrollable`: the page continues below the galaxy, so the wheel scrolls the page (pinch or Ctrl + wheel still zooms). */
type Options = {reducedMotion: boolean; caption: HTMLElement; onHover: (work: GalaxyWork | null) => void; onFocus: (work: GalaxyWork | null) => void;
  scrollable?: boolean};

const ARMS = 3, TWIST = 0.0052, RADIUS = 960, BASE_DIST = 1380, NEAR = 30;
const STAR_RGB = ['255,240,222', '255,206,168', '212,226,255', '164,222,206', '244,166,128', '198,176,255'];
const STAR_FILL = STAR_RGB.map(c => `rgb(${c})`);
/** Nebula tints for the four moments of the day on the page: morning, afternoon, evening, night. */
const MOODS: number[][][] = [
  [[255, 186, 120], [255, 140, 110], [118, 196, 172]],
  [[110, 204, 190], [128, 172, 255], [255, 206, 150]],
  [[244, 128, 100], [206, 118, 172], [255, 186, 120]],
  [[112, 118, 255], [172, 118, 232], [86, 172, 206]],
];
const RINGS = [260, 520, 800];

function mulberry32(seed: number) {
  return () => {
    seed |= 0; seed = seed + 0x6d2b79f5 | 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}
const gauss = (rand: () => number) => Math.sqrt(-2 * Math.log(rand() || 1e-9)) * Math.cos(2 * Math.PI * rand());
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const easeOut = (t: number) => 1 - Math.pow(1 - t, 3);

function radialSprite(rgb: string, size = 64, core = 0.25): HTMLCanvasElement {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const g = canvas.getContext('2d')!;
  const r = size / 2, gradient = g.createRadialGradient(r, r, 0, r, r, r);
  gradient.addColorStop(0, `rgba(${rgb},1)`);
  gradient.addColorStop(core, `rgba(${rgb},0.5)`);
  gradient.addColorStop(1, `rgba(${rgb},0)`);
  g.fillStyle = gradient;
  g.fillRect(0, 0, size, size);
  return canvas;
}

function hexRgb(hex: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return '220,200,180';
  const n = parseInt(m[1], 16);
  return `${n >> 16 & 255},${n >> 8 & 255},${n & 255}`;
}

/** The work, framed with a warm matte, rasterised once so every frame is a cheap bitmap draw. */
function framedSprite(image: HTMLImageElement, aspect: number): HTMLCanvasElement {
  const long = 440;
  const iw = aspect >= 1 ? long : Math.round(long * aspect), ih = aspect >= 1 ? Math.round(long / aspect) : long;
  const matte = Math.round(long * 0.05);
  const canvas = document.createElement('canvas');
  canvas.width = iw + matte * 2;
  canvas.height = ih + matte * 2;
  const g = canvas.getContext('2d')!;
  g.fillStyle = '#f3efe7';
  g.beginPath();
  g.roundRect(0, 0, canvas.width, canvas.height, 6);
  g.fill();
  g.drawImage(image, matte, matte, iw, ih);
  g.strokeStyle = 'rgba(0,0,0,0.14)';
  g.lineWidth = 2;
  g.strokeRect(matte, matte, iw, ih);
  return canvas;
}

/** SVGs without width/height cannot be drawn into a canvas in every browser, so give them a size first. */
async function loadImage(work: GalaxyWork, url: string): Promise<HTMLImageElement | null> {
  let src = url;
  if (/\.svg(\?|$)/.test(url)) {
    try {
      const text = await (await fetch(url)).text();
      const sized = /<svg[^>]*\swidth=/.test(text) ? text : text.replace('<svg', `<svg width="${work.width || 960}" height="${work.height || 640}"`);
      src = URL.createObjectURL(new Blob([sized], {type: 'image/svg+xml'}));
    } catch {/* fall back to the plain URL */}
  }
  return new Promise(resolve => {
    const image = new Image();
    image.decoding = 'async';
    image.onload = () => resolve(image);
    image.onerror = () => resolve(null);
    image.src = src;
  });
}

export class Galaxy {
  private ctx: CanvasRenderingContext2D;
  private W = 1; private H = 1; private dpr = 1;
  // stars, as parallel typed arrays
  private n = 0;
  private px = new Float32Array(0); private py = new Float32Array(0); private pz = new Float32Array(0);
  private size = new Float32Array(0); private phase = new Float32Array(0); private col = new Uint8Array(0);
  private depth = new Float32Array(0); private sx = new Float32Array(0); private sy = new Float32Array(0); private ss = new Float32Array(0);
  private order = new Uint16Array(0);
  private dots: HTMLCanvasElement[];
  private nebulae: {pos: Vec; r: number; slot: number; phase: number}[] = [];
  private cards: Card[] = [];
  private mood = MOODS[0].map(c => [...c]);
  private moodIndex = 0;
  // camera
  private spin = 0; private spinSpeed = 0;
  private az = 0.7; private el = 0.48; private zoom = 1; private dist = BASE_DIST;
  private target: Vec = {x: 0, y: 0, z: 0};
  private center = {x: 0, y: 0};
  private velAz = 0; private velEl = 0;
  private intro = 0; private time = 0; private last = 0; private raf = 0;
  // interaction
  private hover: Card | null = null;
  private focused: Card | null = null;
  private pointer = {x: 0, y: 0, inside: false};
  private pointers = new Map<number, {x: number; y: number}>();
  private drag: {moved: number; t: number} | null = null;
  private pinch: {d: number; zoom: number} | null = null;
  private resizeObserver: ResizeObserver;
  private generation = 0;
  private quiet: {x0: number; y0: number; x1: number; y1: number} | null = null;

  constructor(private canvas: HTMLCanvasElement, private options: Options) {
    this.ctx = canvas.getContext('2d')!;
    this.dots = STAR_RGB.map(c => radialSprite(c, 32, 0.22));
    this.resize();
    this.buildStars(this.W * this.H > 900000 ? 4200 : 2300);
    this.buildNebulae();
    if (options.reducedMotion) this.intro = 1;
    this.center = this.centerGoal();
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(canvas);
    canvas.addEventListener('pointerdown', this.onPointerDown);
    canvas.addEventListener('pointermove', this.onPointerMove);
    canvas.addEventListener('pointerup', this.onPointerUp);
    canvas.addEventListener('pointercancel', this.onPointerUp);
    canvas.addEventListener('pointerleave', this.onPointerLeave);
    canvas.addEventListener('wheel', this.onWheel, {passive: false});
    canvas.addEventListener('keydown', this.onKey);
    this.raf = requestAnimationFrame(this.frame);
  }

  destroy() {
    cancelAnimationFrame(this.raf);
    this.resizeObserver.disconnect();
    this.generation++;
    const c = this.canvas;
    c.removeEventListener('pointerdown', this.onPointerDown);
    c.removeEventListener('pointermove', this.onPointerMove);
    c.removeEventListener('pointerup', this.onPointerUp);
    c.removeEventListener('pointercancel', this.onPointerUp);
    c.removeEventListener('pointerleave', this.onPointerLeave);
    c.removeEventListener('wheel', this.onWheel);
    c.removeEventListener('keydown', this.onKey);
  }

  /** Places the works along the spiral arms. Few works are repeated so the galaxy never looks empty. */
  setWorks(works: GalaxyWork[], resolve: (url: string) => string) {
    const generation = ++this.generation;
    const rand = mulberry32(42);
    const copies = works.length >= 14 ? 1 : works.length >= 7 ? 2 : 3;
    const total = Math.min(60, works.length * copies);
    const cards: Card[] = [];
    for (let i = 0; i < total; i++) {
      const work = works[i % works.length];
      const aspect = work.width > 0 && work.height > 0 ? work.width / work.height : 4 / 3;
      for (let attempt = 0; attempt < 40; attempt++) {
        const r = 180 + ((i + 0.5 + (rand() - 0.5) * 0.8) / total) * 700;
        const arm = i % ARMS;
        const theta = arm * 2 * Math.PI / ARMS + r * TWIST + (rand() - 0.5) * 0.5;
        const home = {x: Math.cos(theta) * r, y: (rand() - 0.5) * 80, z: Math.sin(theta) * r};
        if (attempt < 39 && cards.some(c => Math.hypot(c.home.x - home.x, c.home.y - home.y, c.home.z - home.z) < 160)) continue;
        cards.push({work, home, size: 112 + rand() * 46, phase: rand() * Math.PI * 2, aspect, sprite: null, glow: radialSprite(hexRgb(work.color), 64, 0.3),
          alpha: 0, lift: 0, depth: 0, sx: 0, sy: 0, sw: 0, sh: 0, fade: 1, shown: false});
        break;
      }
    }
    this.cards = cards;
    this.hover = null;
    if (this.focused) this.release();
    const sprites = new Map<string, Promise<HTMLCanvasElement | null>>();
    for (const card of cards) {
      if (!sprites.has(card.work.id)) sprites.set(card.work.id, loadImage(card.work, resolve(card.work.image)).then(image => {
        if (!image) return null;
        const aspect = image.naturalWidth > 0 && image.naturalHeight > 0 ? image.naturalWidth / image.naturalHeight : card.aspect;
        return framedSprite(image, aspect);
      }));
      void sprites.get(card.work.id)!.then(sprite => {
        if (generation !== this.generation || !sprite) return;
        card.sprite = sprite;
        card.aspect = sprite.width / sprite.height;
      });
    }
  }

  /** Where the page's text sits: works drifting through it fade out so the words stay readable. */
  setQuietZone(zone: {x0: number; y0: number; x1: number; y1: number} | null) {this.quiet = zone;}

  setMood(index: number) {this.moodIndex = ((index % MOODS.length) + MOODS.length) % MOODS.length;}

  release() {
    if (!this.focused) return;
    this.focused = null;
    this.options.onFocus(null);
  }

  private focus(card: Card) {
    this.focused = card;
    this.velAz = this.velEl = 0;
    this.options.onFocus(card.work);
  }

  // ------------------------------------------------------------ setup

  private resize() {
    const rect = this.canvas.getBoundingClientRect();
    this.W = Math.max(1, rect.width);
    this.H = Math.max(1, rect.height);
    this.dpr = Math.min(2, window.devicePixelRatio || 1) * (this.W < 700 ? 0.85 : 1);
    this.canvas.width = Math.round(this.W * this.dpr);
    this.canvas.height = Math.round(this.H * this.dpr);
  }

  private buildStars(count: number) {
    const rand = mulberry32(20261207);
    this.n = count;
    this.px = new Float32Array(count); this.py = new Float32Array(count); this.pz = new Float32Array(count);
    this.size = new Float32Array(count); this.phase = new Float32Array(count); this.col = new Uint8Array(count);
    this.depth = new Float32Array(count); this.sx = new Float32Array(count); this.sy = new Float32Array(count); this.ss = new Float32Array(count);
    this.order = new Uint16Array(count);
    for (let i = 0; i < count; i++) {
      let x: number, y: number, z: number, c: number;
      const u = rand();
      if (u < 0.14) { // the bright central bulge
        const r = Math.abs(gauss(rand)) * 130, a = rand() * Math.PI * 2, b = Math.acos(2 * rand() - 1);
        x = r * Math.sin(b) * Math.cos(a); y = r * Math.cos(b) * 0.55; z = r * Math.sin(b) * Math.sin(a);
        c = rand() < 0.7 ? 0 : 1;
      } else if (u < 0.22) { // a sparse far field all around
        const r = 1300 + rand() * 1900, a = rand() * Math.PI * 2, b = Math.acos(2 * rand() - 1);
        x = r * Math.sin(b) * Math.cos(a); y = r * Math.cos(b); z = r * Math.sin(b) * Math.sin(a);
        c = rand() < 0.5 ? 2 : 0;
      } else { // the spiral arms
        const r = 70 + Math.pow(rand(), 0.8) * (RADIUS - 70);
        const arm = Math.floor(rand() * ARMS);
        const theta = arm * 2 * Math.PI / ARMS + r * TWIST + gauss(rand) * (0.11 + 22 / r);
        const spread = 10 + r * 0.05;
        x = Math.cos(theta) * r + gauss(rand) * spread;
        z = Math.sin(theta) * r + gauss(rand) * spread;
        y = gauss(rand) * (8 + 46 * Math.exp(-r / 280));
        const k = rand();
        c = r < 260 ? (k < 0.6 ? 0 : 1) : k < 0.42 ? 2 : k < 0.68 ? 3 : k < 0.84 ? 0 : k < 0.94 ? 4 : 5;
      }
      this.px[i] = x; this.py[i] = y; this.pz[i] = z;
      this.size[i] = 1.3 + Math.pow(rand(), 3.5) * 4.6;
      this.phase[i] = rand() * Math.PI * 2;
      this.col[i] = c;
      this.order[i] = i;
    }
  }

  private buildNebulae() {
    const rand = mulberry32(7);
    for (let i = 0; i < 11; i++) {
      const r = 110 + rand() * 720, arm = i % ARMS;
      const theta = arm * 2 * Math.PI / ARMS + r * TWIST + (rand() - 0.5) * 0.3;
      this.nebulae.push({pos: {x: Math.cos(theta) * r, y: gauss(rand) * 20, z: Math.sin(theta) * r}, r: 200 + rand() * 260, slot: i % 3, phase: rand() * 6.28});
    }
  }

  // ------------------------------------------------------------ animation

  private frame = (now: number) => {
    this.raf = requestAnimationFrame(this.frame);
    const dt = this.last ? Math.min(0.05, (now - this.last) / 1000) : 1 / 60;
    this.last = now;
    this.time += dt;
    this.step(dt);
    this.draw();
  };

  private focal() {return Math.min(this.W * 0.95, this.H * 1.05);}

  private centerGoal() {
    if (this.focused) return {x: this.W * (this.W >= 900 ? 0.42 : 0.5), y: this.H * (this.W >= 900 ? 0.46 : 0.34)};
    return {x: this.W * (this.W >= 900 ? 0.58 : 0.5), y: this.H * (this.W >= 900 ? 0.47 : 0.33)};
  }

  private cardWorld(card: Card): Vec {
    const cs = Math.cos(this.spin), sn = Math.sin(this.spin);
    const bob = this.options.reducedMotion ? 0 : Math.sin(this.time * 0.6 + card.phase) * 7;
    return {x: card.home.x * cs - card.home.z * sn, y: card.home.y + bob, z: card.home.x * sn + card.home.z * cs};
  }

  private step(dt: number) {
    const reduced = this.options.reducedMotion;
    this.intro = reduced ? 1 : Math.min(1, this.intro + dt / 2.8);
    const spinGoal = this.focused || reduced ? 0 : 0.032;
    this.spinSpeed += (spinGoal - this.spinSpeed) * Math.min(1, dt * 2);
    this.spin += this.spinSpeed * dt;
    if (!this.drag) {
      this.az += this.velAz * dt;
      this.el += this.velEl * dt;
      const decay = Math.exp(-dt * 3);
      this.velAz *= decay; this.velEl *= decay;
    }
    this.el = clamp(this.el, 0.2, 1.25);
    const k = 1 - Math.exp(-dt * 3.2);
    const goal = this.focused ? this.cardWorld(this.focused) : {x: 0, y: 0, z: 0};
    this.target.x += (goal.x - this.target.x) * k;
    this.target.y += (goal.y - this.target.y) * k;
    this.target.z += (goal.z - this.target.z) * k;
    const f = this.focal();
    const distGoal = this.focused ? this.focused.size * f / (0.42 * Math.min(this.W, this.H)) : BASE_DIST * this.zoom;
    this.dist += (distGoal - this.dist) * k;
    const cg = this.centerGoal();
    this.center.x += (cg.x - this.center.x) * k;
    this.center.y += (cg.y - this.center.y) * k;
    const m = MOODS[this.moodIndex], mk = Math.min(1, dt * 0.8);
    for (let s = 0; s < 3; s++) for (let c = 0; c < 3; c++) this.mood[s][c] += (m[s][c] - this.mood[s][c]) * mk;
    for (const card of this.cards) {
      if (card.sprite) card.alpha = Math.min(1, card.alpha + dt * 1.2);
      const lifted = card === this.hover || card === this.focused ? 1 : 0;
      card.lift += (lifted - card.lift) * Math.min(1, dt * 8);
    }
  }

  private draw() {
    const {ctx, W, H} = this;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const e = easeOut(this.intro);
    const dist = this.dist * (1 + 1.3 * (1 - e));
    const el = this.el + 0.55 * (1 - e), az = this.az + 0.9 * (1 - e);
    const T = this.target, ce = Math.cos(el);
    const cx = T.x + dist * ce * Math.sin(az), cy = T.y + dist * Math.sin(el), cz = T.z + dist * ce * Math.cos(az);
    let fx = T.x - cx, fy = T.y - cy, fz = T.z - cz;
    const fl = Math.hypot(fx, fy, fz) || 1;
    fx /= fl; fy /= fl; fz /= fl;
    let rx = -fz, rz = fx;
    const rl = Math.hypot(rx, rz) || 1;
    rx /= rl; rz /= rl;
    const ux = -rz * fy, uy = rz * fx - rx * fz, uz = rx * fy;
    const f = this.focal(), ox = this.center.x, oy = this.center.y;
    const cs = Math.cos(this.spin), sn = Math.sin(this.spin);
    const fogNear = dist * 0.35, fogSpan = dist * 1.8;
    const fog = (z: number) => clamp(1.25 - (z - fogNear) / fogSpan * 0.9, 0.18, 1);
    // Projects a point in galaxy coordinates; returns depth (<= NEAR means behind the camera).
    const out = {x: 0, y: 0, s: 0, z: 0};
    const project = (gx: number, gy: number, gz: number) => {
      const wx = gx * cs - gz * sn, wz = gx * sn + gz * cs;
      const vx = wx - cx, vy = gy - cy, vz = wz - cz;
      const z = vx * fx + vy * fy + vz * fz;
      out.z = z;
      if (z <= NEAR) return false;
      const s = f / z;
      out.s = s;
      out.x = ox + (vx * rx + vz * rz) * s;
      out.y = oy - (vx * ux + vy * uy + vz * uz) * s;
      return true;
    };

    ctx.globalCompositeOperation = 'lighter';
    // The warm core.
    if (project(0, 0, 0)) {
      const r = 380 * out.s, g = ctx.createRadialGradient(out.x, out.y, 0, out.x, out.y, r);
      g.addColorStop(0, `rgba(255,226,190,${0.38 * e})`);
      g.addColorStop(0.35, `rgba(255,170,120,${0.10 * e})`);
      g.addColorStop(1, 'rgba(255,170,120,0)');
      ctx.globalAlpha = 1;
      ctx.fillStyle = g;
      ctx.fillRect(out.x - r, out.y - r, r * 2, r * 2);
    }
    // Nebulae in the colours of the current moment.
    for (const nb of this.nebulae) {
      if (!project(nb.pos.x, nb.pos.y, nb.pos.z)) continue;
      const r = nb.r * out.s, c = this.mood[nb.slot];
      const a = 0.17 * fog(out.z) * e * (0.85 + 0.15 * Math.sin(this.time * 0.3 + nb.phase));
      const g = ctx.createRadialGradient(out.x, out.y, 0, out.x, out.y, r);
      g.addColorStop(0, `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`);
      g.addColorStop(1, `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},0)`);
      ctx.fillStyle = g;
      ctx.fillRect(out.x - r, out.y - r, r * 2, r * 2);
    }
    // Faint orbit rings show the plane of the disc.
    ctx.lineWidth = 1;
    for (const radius of RINGS) {
      ctx.beginPath();
      let pen = false;
      for (let i = 0; i <= 120; i++) {
        const a = i / 120 * Math.PI * 2;
        if (!project(Math.cos(a) * radius, 0, Math.sin(a) * radius)) {pen = false; continue;}
        if (pen) ctx.lineTo(out.x, out.y); else ctx.moveTo(out.x, out.y);
        pen = true;
      }
      ctx.strokeStyle = `rgba(255,236,214,${0.055 * e})`;
      ctx.stroke();
    }

    // Stars: project, then keep them sorted far-to-near (insertion sort; the order barely changes between frames).
    const {n, px, py, pz, depth, order} = this;
    for (let i = 0; i < n; i++) {
      if (project(px[i], py[i], pz[i])) {depth[i] = out.z; this.sx[i] = out.x; this.sy[i] = out.y; this.ss[i] = out.s;}
      else depth[i] = -1;
    }
    for (let i = 1; i < n; i++) {
      const v = order[i], d = depth[v];
      let j = i - 1;
      while (j >= 0 && depth[order[j]] < d) {order[j + 1] = order[j]; j--;}
      order[j + 1] = v;
    }
    // Cards.
    const cards = this.cards;
    for (const card of cards) {
      const w = this.cardWorld(card);
      card.shown = false;
      const vx = w.x - cx, vy = w.y - cy, vz = w.z - cz;
      const z = vx * fx + vy * fy + vz * fz;
      card.depth = z;
      if (z <= NEAR * 4) continue;
      const s = f / z * (1 + 0.08 * card.lift);
      card.sx = ox + (vx * rx + vz * rz) * (f / z);
      card.sy = oy - (vx * ux + vy * uy + vz * uz) * (f / z);
      const wide = card.aspect >= 1;
      card.sw = (wide ? card.size : card.size * card.aspect) * s;
      card.sh = (wide ? card.size / card.aspect : card.size) * s;
      // Works that drift very close to the camera fade away instead of sweeping across the page.
      const near = this.focused ? 1 : clamp(1 - (card.sh / H - 0.26) / 0.14, 0, 1);
      card.fade = clamp(fog(z) * 1.1, 0.3, 1) * this.quietness(card.sx, card.sy) * near;
      card.shown = card.sx + card.sw > -200 && card.sx - card.sw < W + 200 && card.sy + card.sh > -200 && card.sy - card.sh < H + 200;
    }
    const sorted = cards.filter(c => c.shown).sort((a, b) => b.depth - a.depth);
    this.updateHover(sorted);

    const twinkle = !this.options.reducedMotion;
    let next = 0;
    for (let k = 0; k < n; k++) {
      const i = order[k], d = depth[i];
      if (d < 0) break;
      while (next < sorted.length && sorted[next].depth > d) this.drawCard(sorted[next++]);
      const p = this.size[i] * this.ss[i] * 0.9;
      if (p < 0.3) continue;
      const a = fog(d) * e * (twinkle ? 0.68 + 0.32 * Math.sin(this.time * 1.7 + this.phase[i]) : 0.85);
      ctx.globalAlpha = a;
      if (p < 1.5) {
        ctx.fillStyle = STAR_FILL[this.col[i]];
        ctx.fillRect(this.sx[i] - p / 2, this.sy[i] - p / 2, p, p);
      } else {
        const g = Math.min(p, 8) * 3.2;
        ctx.drawImage(this.dots[this.col[i]], this.sx[i] - g / 2, this.sy[i] - g / 2, g, g);
      }
    }
    while (next < sorted.length) this.drawCard(sorted[next++]);
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    this.placeCaption();
  }

  private drawCard(card: Card) {
    const ctx = this.ctx, e = easeOut(this.intro);
    const a = card.fade * e;
    if (a < 0.02) return;
    const gw = card.sw * (2.1 + card.lift * 0.4), gh = card.sh * (2.1 + card.lift * 0.4);
    ctx.globalCompositeOperation = 'lighter';
    ctx.globalAlpha = a * (0.28 + 0.3 * card.lift) * (card.sprite ? 1 : 0.6);
    ctx.drawImage(card.glow, card.sx - gw / 2, card.sy - gh / 2, gw, gh);
    if (!card.sprite || card.alpha <= 0) return;
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = a * card.alpha;
    ctx.drawImage(card.sprite, card.sx - card.sw / 2, card.sy - card.sh / 2, card.sw, card.sh);
    if (card.lift > 0.05) {
      ctx.globalAlpha = card.lift * 0.9 * card.alpha;
      ctx.strokeStyle = '#fff';
      ctx.lineWidth = 1.5;
      ctx.strokeRect(card.sx - card.sw / 2 - 3, card.sy - card.sh / 2 - 3, card.sw + 6, card.sh + 6);
    }
    ctx.globalCompositeOperation = 'lighter';
  }

  /** 1 away from the text, fading to 0 over it. */
  private quietness(x: number, y: number) {
    const q = this.quiet;
    if (!q || this.focused) return 1;
    const d = Math.hypot(Math.max(q.x0 - x, 0, x - q.x1), Math.max(q.y0 - y, 0, y - q.y1));
    const t = clamp(d / 140, 0, 1);
    return t * t * (3 - 2 * t);
  }

  private hit(x: number, y: number, sorted: Card[]): Card | null {
    for (let i = sorted.length - 1; i >= 0; i--) {
      const c = sorted[i];
      if (c.sprite && c.alpha > 0.5 && c.fade > 0.25 && Math.abs(x - c.sx) <= c.sw / 2 && Math.abs(y - c.sy) <= c.sh / 2) return c;
    }
    return null;
  }

  private visibleSorted() {return this.cards.filter(c => c.shown).sort((a, b) => b.depth - a.depth);}

  private updateHover(sorted: Card[]) {
    const next = this.pointer.inside && !this.drag ? this.hit(this.pointer.x, this.pointer.y, sorted) : null;
    if (next !== this.hover) {
      this.hover = next;
      this.options.onHover(next && next !== this.focused ? next.work : null);
    }
    this.canvas.style.cursor = this.drag && this.drag.moved > 6 ? 'grabbing' : next ? 'pointer' : 'grab';
  }

  private placeCaption() {
    const caption = this.options.caption, card = this.hover;
    if (!card || card === this.focused || !card.shown) {caption.style.opacity = '0'; return;}
    caption.style.opacity = '1';
    caption.style.transform = `translate(${Math.round(card.sx)}px, ${Math.round(card.sy - card.sh / 2 - 12)}px) translate(-50%, -100%)`;
  }

  // ------------------------------------------------------------ input

  private local(e: PointerEvent | WheelEvent) {
    const rect = this.canvas.getBoundingClientRect();
    return {x: e.clientX - rect.left, y: e.clientY - rect.top};
  }

  private onPointerDown = (e: PointerEvent) => {
    this.canvas.setPointerCapture(e.pointerId);
    const p = this.local(e);
    this.pointers.set(e.pointerId, p);
    this.pointer = {...p, inside: e.pointerType === 'mouse'};
    if (this.pointers.size === 1) {
      this.drag = {moved: 0, t: e.timeStamp};
      this.velAz = this.velEl = 0;
    } else if (this.pointers.size === 2) {
      const [a, b] = [...this.pointers.values()];
      this.pinch = {d: Math.hypot(a.x - b.x, a.y - b.y), zoom: this.zoom};
      if (this.drag) this.drag.moved = 99;
    }
  };

  private onPointerMove = (e: PointerEvent) => {
    const p = this.local(e);
    if (e.pointerType === 'mouse') this.pointer = {...p, inside: true};
    const previous = this.pointers.get(e.pointerId);
    if (!previous) return;
    this.pointers.set(e.pointerId, p);
    if (this.pinch && this.pointers.size === 2) {
      const [a, b] = [...this.pointers.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      this.zoom = clamp(this.pinch.zoom * this.pinch.d / Math.max(d, 1), 0.45, 1.6);
      return;
    }
    if (!this.drag) return;
    const dx = p.x - previous.x, dy = p.y - previous.y;
    this.drag.moved += Math.abs(dx) + Math.abs(dy);
    if (this.drag.moved <= 6) return;
    if (this.focused) this.release();
    const dt = Math.max(0.008, (e.timeStamp - this.drag.t) / 1000);
    this.drag.t = e.timeStamp;
    this.az -= dx * 0.0045;
    this.el = clamp(this.el + dy * 0.0035, 0.2, 1.25);
    if (!this.options.reducedMotion) {
      this.velAz = this.velAz * 0.5 + (-dx * 0.0045 / dt) * 0.5;
      this.velEl = this.velEl * 0.5 + (dy * 0.0035 / dt) * 0.5;
    }
  };

  private onPointerUp = (e: PointerEvent) => {
    const tapped = this.drag && this.drag.moved <= 6 && this.pointers.size === 1;
    this.pointers.delete(e.pointerId);
    if (this.pointers.size < 2) this.pinch = null;
    if (this.pointers.size === 0) this.drag = null;
    if (e.pointerType !== 'mouse') this.pointer.inside = false;
    if (!tapped) return;
    const p = this.local(e);
    const card = this.hit(p.x, p.y, this.visibleSorted());
    if (card) this.focus(card);
    else this.release();
  };

  private onPointerLeave = (e: PointerEvent) => {if (e.pointerType === 'mouse') this.pointer.inside = false;};

  private onWheel = (e: WheelEvent) => {
    if (this.options.scrollable && !e.ctrlKey && !this.focused) return;
    e.preventDefault();
    if (this.focused) {if (e.deltaY > 0) this.release(); return;}
    this.zoom = clamp(this.zoom * Math.exp(e.deltaY * 0.0011), 0.45, 1.6);
  };

  private onKey = (e: KeyboardEvent) => {
    const turn = this.options.reducedMotion ? 0.12 : 0;
    if (e.key === 'ArrowLeft') {this.velAz = -1.1; this.az -= turn;}
    else if (e.key === 'ArrowRight') {this.velAz = 1.1; this.az += turn;}
    else if (e.key === 'ArrowUp') this.el = clamp(this.el + 0.08, 0.2, 1.25);
    else if (e.key === 'ArrowDown') this.el = clamp(this.el - 0.08, 0.2, 1.25);
    else if (e.key === '+' || e.key === '=') this.zoom = clamp(this.zoom * 0.88, 0.45, 1.6);
    else if (e.key === '-') this.zoom = clamp(this.zoom * 1.12, 0.45, 1.6);
    else if (e.key === 'Enter' || e.key === ' ') {
      const ahead = this.visibleSorted().reverse().find(c => c.sprite && c.fade > 0.25 && Math.abs(c.sx - this.center.x) < this.W * 0.3);
      if (ahead) this.focus(ahead);
    } else if (e.key === 'Escape') this.release();
    else return;
    e.preventDefault();
  };
}
