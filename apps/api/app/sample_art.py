"""Original sample artworks, drawn in code, for the test accounts (see demo.py).

Fifteen quiet pieces in different hands - ink ridgelines, colour fields, cut paper, fine lines, a grey sea - so the
library, collections and frames of a test installation look like a gallery instead of a row of grey boxes. They are
generated, not copied: nobody's rights are involved, and they can be handed out with the code.

Every piece is a function of (random generator, size) and returns a PIL image. `render(key, scale)` gives the same
composition every time for the same key.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

LANDSCAPE, PORTRAIT = (1920, 1080), (1080, 1920)


# ---------------------------------------------------------------- tools

def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def gradient(size, stops):
    """Vertical gradient through (position 0..1, colour) stops."""
    width, height = size
    strip = Image.new('RGB', (1, height))
    pixels = strip.load()
    for y in range(height):
        t = y / max(1, height - 1)
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if t <= p1:
                pixels[0, y] = lerp(c0, c1, 0 if p1 == p0 else (t - p0) / (p1 - p0))
                break
        else:
            pixels[0, y] = stops[-1][1]
    return strip.resize(size)


def grain(image, amount):
    """Paper tooth / film grain."""
    noise = Image.effect_noise(image.size, amount).convert('RGB')
    return ImageChops.add(image, noise, 1, -128)


def paint(image, mask, color, blur=0.0):
    """Lay a colour through a mask, optionally with soft edges."""
    if blur:
        mask = mask.filter(ImageFilter.GaussianBlur(blur))
    image.paste(Image.new('RGB', image.size, color), (0, 0), mask)


def new_mask(size):
    mask = Image.new('L', size, 0)
    return mask, ImageDraw.Draw(mask)


def wave(rng, parts=3):
    """A smooth, repeatable curve x -> -1..1 made of a few sines."""
    terms = [(rng.uniform(0.6, 1.4) * (i + 1), rng.uniform(0, math.tau), 1 / (i + 1.3)) for i in range(parts)]
    total = sum(weight for _, _, weight in terms)
    return lambda x: sum(weight * math.sin(x * freq * math.tau + phase) for freq, phase, weight in terms) / total


def blob(rng, cx, cy, radius, lobes=(2, 5), wobble=0.22, points=180):
    """A hand-cut, closed organic outline."""
    terms = [(k, rng.uniform(0, math.tau), rng.uniform(0.3, 1) * wobble / (k - 0.5)) for k in range(lobes[0], lobes[1] + 1)]
    outline = []
    for i in range(points):
        angle = i / points * math.tau
        r = radius * (1 + sum(amp * math.sin(k * angle + phase) for k, phase, amp in terms))
        outline.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return outline


def seal(image, x, y, side, color=(176, 52, 40)):
    """A small red seal, as on an ink painting."""
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((x, y, x + side, y + side), radius=side * 0.12, fill=color)
    light, inset, bar = lerp(color, (244, 226, 214), 0.82), side * 0.22, max(1, round(side * 0.075))
    draw.line((x + inset, y + inset, x + side - inset, y + inset), fill=light, width=bar)
    draw.line((x + side / 2, y + inset, x + side / 2, y + side - inset), fill=light, width=bar)
    draw.line((x + inset, y + side - inset, x + side - inset, y + side - inset), fill=light, width=bar)
    draw.line((x + inset, y + side / 2, x + side - inset, y + side / 2), fill=light, width=bar)


# ---------------------------------------------------------------- pieces

def ridges(rng, size, paper=((238, 232, 219), (230, 223, 208), (214, 206, 189)), far=(176, 186, 187), near=(36, 46, 50),
           sun=(198, 92, 68), mist=(240, 236, 226)):
    """Ink ridgelines receding into mist."""
    width, height = size
    image = gradient(size, [(0, paper[0]), (0.6, paper[1]), (1, paper[2])])
    if sun:
        mask, draw = new_mask(size)
        cx, cy, r = width * rng.uniform(0.66, 0.78), height * 0.22, height * 0.062
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=235)
        paint(image, mask, sun, blur=height * 0.002)
    layers = 6
    for i in range(layers):
        t = i / (layers - 1)
        base, amp, curve = height * (0.40 + 0.105 * i), height * (0.055 + 0.03 * i), wave(rng, 4)
        mask, draw = new_mask(size)
        outline = [(x, base - amp * (0.5 + 0.5 * curve(x / width * (1.1 + 0.25 * i)))) for x in range(0, width + 8, 8)]
        draw.polygon(outline + [(width, height), (0, height)], fill=255)
        paint(image, mask, lerp(far, near, t ** 1.25), blur=max(0.6, (1 - t) * height * 0.0035))
        if i < layers - 1:  # mist pooling at the foot of each ridge
            veil = gradient(size, [(0, (0, 0, 0)), (max(0.0, base / height - 0.02), (0, 0, 0)), (min(1.0, base / height + 0.085), (150, 150, 150)),
                                   (min(1.0, base / height + 0.16), (0, 0, 0)), (1, (0, 0, 0))]).convert('L')
            image.paste(Image.new('RGB', size, mist), (0, 0), ImageChops.multiply(veil, mask))
    seal(image, width * 0.905, height * 0.80, height * 0.052)
    return grain(image, 7)


def snow(rng, size):
    return ridges(rng, size, paper=((236, 239, 241), (228, 232, 235), (214, 219, 223)), far=(196, 204, 210), near=(70, 82, 92),
                  sun=None, mist=(244, 246, 247))


def colour_field(rng, size):
    """Soft rectangles of colour breathing against a dark ground."""
    width, height = size
    image = Image.new('RGB', size, (58, 22, 30))
    fields = [((0.09, 0.08, 0.91, 0.47), (214, 92, 48)), ((0.09, 0.52, 0.91, 0.74), (150, 34, 62)), ((0.09, 0.78, 0.91, 0.93), (238, 158, 76))]
    for (x0, y0, x1, y1), color in fields:
        mask, draw = new_mask(size)
        jitter = lambda: rng.uniform(-0.008, 0.008)  # noqa: E731
        draw.rectangle((width * (x0 + jitter()), height * (y0 + jitter()), width * (x1 + jitter()), height * (y1 + jitter())), fill=232)
        paint(image, mask, color, blur=height * 0.028)
        glow, draw = new_mask(size)
        draw.rectangle((width * (x0 + 0.06), height * (y0 + 0.06), width * (x1 - 0.06), height * (y1 - 0.05)), fill=46)
        paint(image, glow, lerp(color, (255, 236, 214), 0.5), blur=height * 0.06)
    return grain(image, 9)


def moon(rng, size):
    """A pale moon and its broken reflection."""
    width, height = size
    horizon = 0.58
    image = gradient(size, [(0, (14, 26, 48)), (horizon - 0.01, (44, 78, 98)), (horizon, (24, 48, 68)), (1, (8, 16, 28))])
    cx, cy, r = width * 0.5, height * 0.29, height * 0.118
    halo, draw = new_mask(size)
    draw.ellipse((cx - r * 2.3, cy - r * 2.3, cx + r * 2.3, cy + r * 2.3), fill=70)
    paint(image, halo, (150, 178, 190), blur=height * 0.09)
    disc, draw = new_mask(size)
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    paint(image, disc, (238, 230, 206), blur=height * 0.0018)
    shade, draw = new_mask(size)
    for _ in range(7):  # faint seas on the moon
        sx, sy, sr = cx + rng.uniform(-0.55, 0.55) * r, cy + rng.uniform(-0.55, 0.55) * r, rng.uniform(0.1, 0.28) * r
        draw.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=26)
    paint(image, ImageChops.multiply(shade.filter(ImageFilter.GaussianBlur(height * 0.012)), disc), (150, 150, 140))
    glints, draw = new_mask(size)
    y = height * (horizon + 0.02)
    while y < height * 0.97:
        depth = (y / height - horizon) / (1 - horizon)
        half = r * (0.35 + 2.2 * depth) * rng.uniform(0.25, 1)
        offset = rng.uniform(-0.7, 0.7) * r * (0.25 + depth * 1.6)
        thickness = height * (0.0026 + 0.0075 * depth)
        draw.rounded_rectangle((cx + offset - half, y, cx + offset + half, y + thickness), radius=thickness / 2,
                               fill=round(235 * (1 - depth * 0.7) * rng.uniform(0.55, 1)))
        y += thickness * rng.uniform(1.7, 3.6)
    paint(image, glints, (232, 224, 198), blur=height * 0.0034)
    return grain(image, 6)


def geometry(rng, size):
    """Circles, quarters and squares on a grid."""
    width, height = size
    paper, ink = (236, 228, 209), (29, 29, 27)
    palette = [(212, 82, 48), (40, 72, 122), (232, 182, 70), ink, (208, 196, 170), (58, 122, 110)]
    big = Image.new('RGB', (width * 2, height * 2), paper)
    draw = ImageDraw.Draw(big)
    rows = 4 if width >= height else 7
    cell = big.height * 0.86 / rows
    cols = int(big.width * 0.94 // cell)
    left, top = (big.width - cols * cell) / 2, (big.height - rows * cell) / 2
    for row in range(rows):
        for col in range(cols):
            x0, y0 = left + col * cell, top + row * cell
            x1, y1, kind = x0 + cell, y0 + cell, rng.choice('ooqqqhhscce')
            ground, color = rng.choice([paper, paper, (226, 216, 194), ink]), rng.choice(palette)
            while color == ground:
                color = rng.choice(palette)
            draw.rectangle((x0, y0, x1, y1), fill=ground)
            if kind == 'o':
                pad = cell * 0.1
                draw.ellipse((x0 + pad, y0 + pad, x1 - pad, y1 - pad), fill=color)
            elif kind == 'q':
                corner = rng.choice([(x0 - cell, y0 - cell, 0), (x0, y0 - cell, 90), (x0, y0, 180), (x0 - cell, y0, 270)])
                draw.pieslice((corner[0], corner[1], corner[0] + 2 * cell, corner[1] + 2 * cell), corner[2], corner[2] + 90, fill=color)
            elif kind == 'h':
                turn = rng.choice([0, 90, 180, 270])
                draw.pieslice((x0, y0, x1, y1), turn, turn + 180, fill=color)
            elif kind == 's':
                pad = cell * 0.22
                draw.rectangle((x0 + pad, y0 + pad, x1 - pad, y1 - pad), fill=color)
            elif kind == 'c':
                for step, ring in enumerate((0.08, 0.24, 0.38)):
                    pad = cell * ring
                    draw.ellipse((x0 + pad, y0 + pad, x1 - pad, y1 - pad), fill=color if step % 2 == 0 else ground)
    return grain(big.resize(size, Image.Resampling.LANCZOS), 5)


def cutouts(rng, size):
    """Cut-paper shapes scattered like a garden seen from above."""
    width, height = size
    palette = [(34, 70, 158), (230, 102, 82), (56, 128, 96), (242, 186, 58), (30, 34, 42), (236, 150, 160)]
    big = Image.new('RGB', (width * 2, height * 2), (244, 238, 226))
    draw = ImageDraw.Draw(big)
    unit = min(big.size)
    spots = [(0.14, 0.26), (0.36, 0.7), (0.52, 0.27), (0.72, 0.68), (0.88, 0.3), (0.2, 0.8), (0.62, 0.5), (0.9, 0.82), (0.36, 0.2)]
    rng.shuffle(spots)
    for index, (fx, fy) in enumerate(spots):
        cx, cy = big.width * (fx + rng.uniform(-0.03, 0.03)), big.height * (fy + rng.uniform(-0.04, 0.04))
        color = palette[index % len(palette)]
        if index % 3 == 2:  # a frond: deep lobes around a centre
            lobes, phase, radius = rng.choice([5, 6, 7]), rng.uniform(0, math.tau), unit * rng.uniform(0.1, 0.15)
            outline = []
            for i in range(360):
                angle = i / 360 * math.tau
                r = radius * (0.34 + 0.66 * abs(math.sin(lobes * angle / 2 + phase)) ** 0.8)
                outline.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
        else:
            outline = blob(rng, cx, cy, unit * rng.uniform(0.09, 0.17), wobble=0.3)
        draw.polygon(outline, fill=color)
    return grain(big.resize(size, Image.Resampling.LANCZOS), 5)


def fine_lines(rng, size, bands=((238, 224, 218), (224, 231, 236), (241, 236, 222), (229, 226, 237), (236, 229, 221))):
    """Pencil lines over the faintest washes of colour."""
    width, height = size
    image = Image.new('RGB', size, (243, 240, 233))
    wash = Image.new('RGB', size, bands[0])
    draw = ImageDraw.Draw(wash)
    step = height / len(bands)
    for index, color in enumerate(bands):
        draw.rectangle((0, index * step, width, (index + 1) * step), fill=color)
    wash = wash.filter(ImageFilter.GaussianBlur(height * 0.045))
    margin_x, margin_y = width * 0.1, height * 0.11
    box = (round(margin_x), round(margin_y), round(width - margin_x), round(height - margin_y))
    image.paste(wash.crop(box), box[:2])
    lines, draw = new_mask(size)
    count = 46 if width >= height else 82
    gap = (box[3] - box[1]) / count
    for index in range(count + 1):
        y = box[1] + index * gap + rng.uniform(-0.4, 0.4)
        draw.line((box[0], y, box[2], y), fill=rng.randint(70, 120), width=max(1, round(height / 900)))
    paint(image, lines, (88, 86, 92))
    return grain(image, 6)


def dunes(rng, size):
    """Dunes at the last light."""
    width, height = size
    image = gradient(size, [(0, (58, 42, 76)), (0.3, (150, 78, 92)), (0.5, (226, 138, 96)), (0.58, (244, 198, 140)), (1, (244, 198, 140))])
    sun, draw = new_mask(size)
    cx, cy, r = width * 0.3, height * 0.5, height * 0.075
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    paint(image, sun, (252, 232, 190), blur=height * 0.004)
    colors = [(226, 160, 108), (204, 124, 88), (170, 92, 80), (128, 68, 72), (88, 48, 62), (52, 30, 46)]
    for index, color in enumerate(colors):
        base, amp, curve = height * (0.56 + 0.075 * index), height * (0.035 + 0.012 * index), wave(rng, 2)
        mask, draw = new_mask(size)
        outline = [(x, base - amp * curve(x / width * (0.55 + 0.1 * index))) for x in range(0, width + 8, 8)]
        draw.polygon(outline + [(width, height), (0, height)], fill=255)
        paint(image, mask, color, blur=height * 0.0012)
        ridge, draw = new_mask(size)  # light catching the crest
        draw.line(outline, fill=58, width=max(2, round(height * 0.005)))
        paint(image, ImageChops.multiply(ridge.filter(ImageFilter.GaussianBlur(height * 0.004)), mask), lerp(color, (255, 226, 190), 0.6))
    return grain(image, 7)


def terrazzo(rng, size):
    """Chips of stone set in pale plaster."""
    width, height = size
    palette = [(196, 104, 78), (122, 146, 124), (44, 62, 92), (224, 176, 84), (226, 186, 178), (58, 58, 60), (168, 150, 130)]
    big = Image.new('RGB', (width * 2, height * 2), (236, 230, 219))
    draw = ImageDraw.Draw(big)
    unit = min(big.size)
    for _ in range(190):
        cx, cy, radius = rng.uniform(0, big.width), rng.uniform(0, big.height), unit * rng.choice([0.012, 0.018, 0.026, 0.04, 0.058])
        corners = rng.randint(4, 6)
        turn = rng.uniform(0, math.tau)
        outline = [(cx + radius * rng.uniform(0.55, 1) * math.cos(turn + i / corners * math.tau),
                    cy + radius * rng.uniform(0.55, 1) * math.sin(turn + i / corners * math.tau)) for i in range(corners)]
        draw.polygon(outline, fill=rng.choice(palette))
    return grain(big.resize(size, Image.Resampling.LANCZOS), 6)


def windows(rng, size):
    """A city after dark: every lit window is somebody's evening."""
    width, height = size
    image = gradient(size, [(0, (10, 14, 32)), (0.7, (28, 34, 66)), (1, (52, 46, 78))])
    draw = ImageDraw.Draw(image)
    lit = [(250, 214, 140), (244, 188, 110), (252, 232, 186), (170, 204, 226)]
    x = -width * 0.01
    while x < width:
        tower, top = width * rng.uniform(0.045, 0.085), height * rng.uniform(0.16, 0.62)
        wall = lerp((14, 16, 30), (30, 32, 54), rng.random())
        draw.rectangle((x, top, x + tower, height), fill=wall)
        pane_w, pane_h = width * 0.0072, height * 0.016
        cols = max(1, int((tower - pane_w) // (pane_w * 2.1)))
        inset = (tower - cols * pane_w * 2.1 + pane_w * 1.1) / 2
        y = top + pane_h * 1.6
        while y < height - pane_h:
            for col in range(cols):
                if rng.random() < 0.34:
                    px = x + inset + col * pane_w * 2.1
                    draw.rectangle((px, y, px + pane_w, y + pane_h), fill=rng.choice(lit))
            y += pane_h * 2.2
        x += tower + width * rng.uniform(0.002, 0.012)
    glow = image.filter(ImageFilter.GaussianBlur(height * 0.008))
    return grain(ImageChops.lighter(image, ImageChops.multiply(glow, Image.new('RGB', size, (150, 150, 150)))), 5)


def branch(rng, size):
    """One branch, a few leaves, three berries."""
    width, height = size
    big = gradient((width * 2, height * 2), [(0, (229, 234, 224)), (1, (214, 222, 208))])
    draw = ImageDraw.Draw(big)
    w, h = big.size
    green, dark = (52, 96, 74), (38, 66, 54)
    start, bend, end = (w * 0.24, h * 0.93), (w * 0.34, h * 0.42), (w * 0.72, h * 0.1)
    stem = []
    for i in range(121):
        t = i / 120
        stem.append(((1 - t) ** 2 * start[0] + 2 * (1 - t) * t * bend[0] + t ** 2 * end[0],
                     (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * bend[1] + t ** 2 * end[1]))
    draw.line(stem, fill=dark, width=round(w * 0.011), joint='curve')
    unit = min(w, h)
    for index, at in enumerate(range(16, 116, 11)):
        (x, y), (nx, ny) = stem[at], stem[min(120, at + 3)]
        heading = math.degrees(math.atan2(ny - y, nx - x))
        side = 1 if index % 2 else -1
        length, breadth = unit * rng.uniform(0.17, 0.25), unit * rng.uniform(0.06, 0.085)
        leaf = Image.new('RGBA', (round(length * 2.2), round(length * 2.2)), (0, 0, 0, 0))
        centre = leaf.width / 2
        ImageDraw.Draw(leaf).ellipse((centre, centre - breadth / 2, centre + length, centre + breadth / 2),
                                     fill=(*lerp(green, (96, 142, 104), rng.random() * 0.6), 255))
        ImageDraw.Draw(leaf).line((centre, centre, centre + length * 0.92, centre), fill=(*dark, 255), width=max(2, round(w * 0.002)))
        leaf = leaf.rotate(-(heading + side * rng.uniform(42, 68)), resample=Image.Resampling.BICUBIC)
        big.paste(leaf, (round(x - centre), round(y - centre)), leaf)
    for t, dx, dy in ((104, 0.05, 0.012), (110, 0.085, 0.03), (116, 0.045, 0.045)):
        x, y, r = stem[t][0] + w * dx, stem[t][1] + h * dy, unit * 0.023
        draw.line((stem[t][0], stem[t][1], x, y), fill=dark, width=max(2, round(w * 0.004)))
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(186, 58, 48))
        draw.ellipse((x - r * 0.45, y - r * 0.5, x - r * 0.05, y - r * 0.1), fill=(226, 130, 112))
    image = big.resize(size, Image.Resampling.LANCZOS)
    seal(image, width * 0.80, height * 0.875, width * 0.062)
    return grain(image, 6)


def concentric(rng, size):
    """Squares with rings: a colour study."""
    width, height = size
    palette = [(214, 74, 52), (238, 178, 62), (42, 84, 146), (36, 122, 110), (232, 136, 146), (244, 232, 206), (30, 30, 38),
               (126, 78, 146), (240, 122, 64), (104, 168, 196)]
    big = Image.new('RGB', (width * 2, height * 2), (26, 26, 32))
    draw = ImageDraw.Draw(big)
    rows = 3 if width >= height else 5
    cell = big.height * 0.9 / rows
    cols = int(big.width * 0.96 // cell)
    left, top, gap = (big.width - cols * cell) / 2, (big.height - rows * cell) / 2, cell * 0.035
    for row in range(rows):
        for col in range(cols):
            x0, y0 = left + col * cell + gap, top + row * cell + gap
            side = cell - 2 * gap
            colors = rng.sample(palette, 5)
            draw.rectangle((x0, y0, x0 + side, y0 + side), fill=colors[0])
            cx, cy = x0 + side / 2 + rng.uniform(-0.03, 0.03) * side, y0 + side / 2 + rng.uniform(-0.03, 0.03) * side
            for ring, color in zip((0.46, 0.35, 0.24, 0.13), colors[1:]):
                r = side * ring * rng.uniform(0.93, 1.05)
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)
    return grain(big.resize(size, Image.Resampling.LANCZOS), 7)


def blue(rng, size):
    """One blue, laid on paper."""
    width, height = size
    image = Image.new('RGB', size, (238, 234, 224))
    field = Image.new('RGB', size, (24, 44, 150))
    draw = ImageDraw.Draw(field)
    for _ in range(46):
        cx, cy, r = rng.uniform(0, width), rng.uniform(0, height), height * rng.uniform(0.08, 0.3)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=lerp((14, 28, 118), (44, 76, 190), rng.random()))
    field = field.filter(ImageFilter.GaussianBlur(height * 0.07))
    mask, draw = new_mask(size)
    mx, my = width * 0.085, height * 0.1
    edge = [(mx + rng.uniform(-3, 3), my + rng.uniform(-3, 3)), (width - mx + rng.uniform(-3, 3), my + rng.uniform(-3, 3)),
            (width - mx + rng.uniform(-3, 3), height - my + rng.uniform(-3, 3)), (mx + rng.uniform(-3, 3), height - my + rng.uniform(-3, 3))]
    draw.polygon(edge, fill=255)
    image.paste(field, (0, 0), mask.filter(ImageFilter.GaussianBlur(height * 0.0022)))
    return grain(image, 10)


def horizon(rng, size):
    """Sea and sky, nothing else."""
    width, height = size
    line = 0.5
    image = gradient(size, [(0, (188, 189, 188)), (line - 0.002, (230, 229, 226)), (line + 0.002, (128, 130, 132)), (1, (44, 46, 50))])
    swell, draw = new_mask(size)
    y = height * (line + 0.012)
    while y < height:
        depth = (y / height - line) / (1 - line)
        for _ in range(int(5 + 9 * (1 - depth))):
            x, length = rng.uniform(-0.1, 1) * width, width * rng.uniform(0.03, 0.2) * (0.4 + depth)
            draw.line((x, y, x + length, y), fill=rng.randint(14, 46), width=max(1, round(height * 0.0014 * (1 + 2 * depth))))
        y += height * (0.004 + 0.012 * depth)
    paint(image, swell, (236, 236, 234), blur=height * 0.0016)
    return grain(image.filter(ImageFilter.GaussianBlur(height * 0.0009)), 9)


def study(rng, size):
    return fine_lines(rng, size, bands=((226, 234, 226), (240, 232, 214), (224, 228, 238), (238, 226, 226)))


# key -> (painter, size)
PIECES = {
    'ridges': (ridges, LANDSCAPE), 'moon': (moon, LANDSCAPE), 'branch': (branch, PORTRAIT), 'fine_lines': (fine_lines, LANDSCAPE),
    'horizon': (horizon, LANDSCAPE), 'blue': (blue, LANDSCAPE), 'snow': (snow, LANDSCAPE), 'study': (study, PORTRAIT),
    'geometry': (geometry, LANDSCAPE), 'concentric': (concentric, LANDSCAPE), 'cutouts': (cutouts, LANDSCAPE),
    'colour_field': (colour_field, LANDSCAPE), 'dunes': (dunes, LANDSCAPE), 'terrazzo': (terrazzo, LANDSCAPE), 'windows': (windows, LANDSCAPE),
}


def render(key: str, scale: float = 1.0) -> Image.Image:
    """The piece `key`, the same composition every time. `scale` < 1 draws a small one quickly (tests)."""
    painter, (width, height) = PIECES[key]
    size = (max(64, round(width * scale)), max(64, round(height * scale)))
    return painter(random.Random('artframe:' + key), size)
