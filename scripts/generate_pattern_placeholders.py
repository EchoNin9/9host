#!/usr/bin/env python3
"""Generate the neutral placeholder images used by the section patterns (T-54).

Every image is drawn here from shapes and gradients: no photos, no third-party artwork, no text,
so there is nothing to license from anyone else (docs/PATTERNS.md). The colours are muted
neutrals so they sit well with every palette and template.

    python3 scripts/generate_pattern_placeholders.py   # needs Pillow; writes frontend/src/patterns/media/

The output is deterministic (fixed seeds), so re-running it gives the same files.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "frontend" / "src" / "patterns" / "media"

# (sky top, sky bottom, far, mid, near, sun) per scene: muted, palette-neutral tones.
SCENES = {
    "scene-1": ((226, 221, 210), (240, 236, 228), (196, 186, 170), (166, 154, 136), (126, 116, 102), (246, 232, 206)),
    "scene-2": ((214, 222, 224), (236, 240, 240), (180, 194, 196), (142, 160, 164), (98, 116, 122), (240, 238, 226)),
    "scene-3": ((224, 226, 214), (240, 241, 232), (190, 198, 176), (150, 164, 138), (104, 120, 98), (244, 236, 210)),
    "scene-4": ((232, 220, 214), (244, 236, 232), (204, 180, 168), (172, 142, 128), (128, 100, 90), (248, 230, 214)),
    "scene-5": ((218, 218, 226), (238, 238, 242), (186, 184, 200), (150, 148, 168), (108, 106, 128), (238, 234, 242)),
    "scene-6": ((230, 226, 218), (242, 240, 234), (200, 194, 182), (164, 158, 146), (90, 88, 84), (250, 244, 228)),
}
PEOPLE = {
    "person-1": ((222, 214, 204), (150, 128, 112)),
    "person-2": ((208, 218, 222), (104, 122, 132)),
    "person-3": ((218, 222, 208), (122, 134, 104)),
    "person-4": ((226, 212, 214), (140, 108, 114)),
}
LOGO_INK = (124, 124, 132)  # mid grey: readable on light and dark palettes


def _gradient(size, top, bottom) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size)
    px = img.load()
    for y in range(h):
        t = y / (h - 1)
        c = tuple(round(a + (b - a) * t) for a, b in zip(top, bottom))
        for x in range(w):
            px[x, y] = c
    return img


def _ridge(draw, w, h, base, amp, colour, rnd, waves=3):
    phase = [rnd.uniform(0, math.tau) for _ in range(waves)]
    freq = [rnd.uniform(0.6, 2.4) for _ in range(waves)]
    pts = [(0, h)]
    for x in range(0, w + 8, 8):
        y = base + sum(amp / (i + 1) * math.sin(freq[i] * x / w * math.tau + phase[i]) for i in range(waves))
        pts.append((x, y))
    pts.append((w, h))
    draw.polygon(pts, fill=colour)


def scene(name, colours, size=(1600, 1000)) -> Image.Image:
    top, bottom, far, mid, near, sun = colours
    rnd = random.Random(name)
    w, h = size
    img = _gradient(size, top, bottom)
    glow = Image.new("RGBA", size, sun + (0,))  # sun-coloured transparent: no dark halo when blurred
    gd = ImageDraw.Draw(glow)
    cx, cy, r = rnd.uniform(0.2, 0.8) * w, rnd.uniform(0.18, 0.34) * h, h * 0.11
    gd.ellipse((cx - r * 2.2, cy - r * 2.2, cx + r * 2.2, cy + r * 2.2), fill=sun + (70,))
    glow = glow.filter(ImageFilter.GaussianBlur(60))
    img.paste(glow, (0, 0), glow)
    d = ImageDraw.Draw(img)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=sun)
    _ridge(d, w, h, h * 0.55, h * 0.08, far, rnd)
    _ridge(d, w, h, h * 0.68, h * 0.07, mid, rnd)
    _ridge(d, w, h, h * 0.82, h * 0.05, near, rnd)
    return img


def person(name, colours, size=480) -> Image.Image:
    bg, ink = colours
    img = _gradient((size, size), tuple(min(255, c + 12) for c in bg), bg)
    d = ImageDraw.Draw(img)
    s = size
    d.ellipse((s * 0.34, s * 0.2, s * 0.66, s * 0.52), fill=ink)              # head
    d.ellipse((s * 0.14, s * 0.58, s * 0.86, s * 1.3), fill=ink)              # shoulders
    return img


def logo(index: int, size=(360, 120)) -> Image.Image:
    """An abstract mark and a few 'word' bars: reads as a logo without any name in it."""
    w, h = size
    img = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))  # drawn at 2x, downsampled for smooth edges
    d = ImageDraw.Draw(img)
    s, cy = h * 2, h
    m = s * 0.3
    x0 = 24
    if index == 1:
        d.ellipse((x0, cy - m, x0 + 2 * m, cy + m), fill=LOGO_INK)
        d.ellipse((x0 + m * 0.55, cy - m * 0.45, x0 + m * 1.45, cy + m * 0.45), fill=(0, 0, 0, 0))
    elif index == 2:
        d.polygon([(x0, cy + m), (x0 + m, cy - m), (x0 + 2 * m, cy + m)], fill=LOGO_INK)
    elif index == 3:
        d.rounded_rectangle((x0, cy - m, x0 + 2 * m, cy + m), radius=m * 0.45, fill=LOGO_INK)
        d.rectangle((x0 + m * 0.8, cy - m * 0.6, x0 + m * 1.2, cy + m * 0.6), fill=(0, 0, 0, 0))
    elif index == 4:
        for i in range(3):
            d.rectangle((x0 + i * m * 0.75, cy - m + i * m * 0.5, x0 + i * m * 0.75 + m * 0.5, cy + m), fill=LOGO_INK)
    else:
        d.polygon([(x0 + m, cy - m), (x0 + 2 * m, cy), (x0 + m, cy + m), (x0, cy)], fill=LOGO_INK)
    tx = x0 + 2 * m + 36
    rnd = random.Random(f"logo-{index}")
    words = [rnd.randint(120, 220), rnd.randint(80, 160)]
    d.rounded_rectangle((tx, cy - 44, tx + words[0], cy - 8), radius=10, fill=LOGO_INK)
    d.rounded_rectangle((tx, cy + 10, tx + words[1], cy + 30), radius=8, fill=LOGO_INK)
    return img.resize(size, Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, colours in SCENES.items():
        scene(name, colours).save(OUT / f"{name}.jpg", "JPEG", quality=82, optimize=True, progressive=True)
    for name, colours in PEOPLE.items():
        person(name, colours).save(OUT / f"{name}.jpg", "JPEG", quality=84, optimize=True)
    for i in range(1, 6):
        logo(i).save(OUT / f"logo-{i}.png", "PNG", optimize=True)
    print(f"wrote {len(list(OUT.iterdir()))} files to {OUT}")


if __name__ == "__main__":
    main()
