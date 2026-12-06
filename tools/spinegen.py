"""Spine images built from the book's own cover.

A spine is a flat field of the cover's edge colour (or two or three hard-edged
blocks of it), the short title on one line in the cover's lettering colour and
a matching typeface, the author's surname and a small publisher mark at the
foot. The image is 1000 px tall and completely flat: no blur, shading, rounded
corners or label boxes. All lighting is added by the page's CSS, so a
photographed spine can sit in the same scene.

Per-book choices (typeface, case, colours, title) live in
data/spine-style.json; anything not set there is worked out from the cover.

    render(book, cover_path, fonts_dir, style) -> (PIL.Image, info)
    from_photo(path) -> PIL.Image
"""
import colorsys
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from sizes import h01, spine_title

GEN_VERSION = "8"   # bump to re-render every generated spine
H = 1000

# class -> (font file, set the title in capitals by default)
FACES = {
    "anton": ("Anton-Regular.ttf", True),             # heavy condensed display
    "oswald": ("Oswald-Bold.ttf", True),              # bold condensed
    "bebas": ("BebasNeue-Regular.ttf", True),         # tall condensed caps
    "cond": ("BarlowCondensed-SemiBold.ttf", True),   # plain condensed
    "thin": ("PathwayGothicOne-Regular.ttf", True),   # thin condensed
    "geo": ("Poppins-Bold.ttf", True),                # bold geometric
    "heavy": ("Poppins-ExtraBold.ttf", True),         # heavy geometric
    "light": ("Poppins-Light.ttf", True),             # light geometric
    "sans": ("Poppins-Medium.ttf", False),
    "serif": ("Spectral-Bold.ttf", False),
    "serifcaps": ("PlayfairDisplaySC-Bold.ttf", True),
    "didone": ("AbrilFatface-Regular.ttf", False),
    "display": ("DMSerifDisplay-Regular.ttf", False),
    "slab": ("ZillaSlab-Bold.ttf", False),
    "slabheavy": ("AlfaSlabOne-Regular.ttf", True),
    "techno": ("Michroma-Regular.ttf", True),         # wide techno
    "russo": ("RussoOne-Regular.ttf", True),          # squared techno
    "square": ("Rajdhani-Bold.ttf", True),            # squared condensed
}
AUTHOR_FACE = "BarlowCondensed-SemiBold.ttf"
BY_WEIGHT = {
    "light": ["light", "thin", "cond"],
    "medium": ["serif", "sans", "serifcaps", "cond", "slab", "display", "square"],
    "heavy": ["anton", "heavy", "oswald", "geo", "slabheavy", "bebas"],
}
PAPER, INK = (245, 240, 228), (24, 22, 20)


def check_fonts(fonts_dir):
    """-> list of missing font files (the build refuses to run without them)."""
    need = {f for f, _ in FACES.values()} | {AUTHOR_FACE}
    return sorted(f for f in need if not (Path(fonts_dir) / f).is_file())


# ---- colour ----------------------------------------------------------------

def _hex(c):
    return "#%02x%02x%02x" % tuple(int(round(v)) for v in c)


def _rgb(s):
    if isinstance(s, (tuple, list)):
        return tuple(int(v) for v in s)
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def lum(c):
    def f(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])


def contrast(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _zones(rows):
    """Split the cover's edge (one colour per row) into 2-3 hard-edged blocks, or None."""
    n = len(rows)
    cuts, start = [0], 0
    i = 0
    while i < n - 4:
        seg = np.median(rows[start:i + 1], axis=0)
        ahead = np.median(rows[i + 1:i + 5], axis=0)
        if i - start >= 4 and np.abs(ahead - seg).max() > 42:
            cuts.append(i + 1)
            start = i + 1
            i += 4
        i += 1
    cuts.append(n)
    segs = [(cuts[k], cuts[k + 1]) for k in range(len(cuts) - 1)]
    if not 2 <= len(segs) <= 3:
        return None
    out = []
    for a, b in segs:
        if b - a < 0.1 * n:
            return None
        col = np.median(rows[a:b], axis=0)
        if np.abs(rows[a:b] - col).mean() > 12:
            return None
        out.append((a / n, tuple(int(v) for v in col)))
    return out


def analyse(cover):
    """Colours and lettering weight from a cover image."""
    im = cover.convert("RGB").resize((120, 180), Image.LANCZOS)
    a = np.asarray(im).astype(float)
    strip = a[:, :10]                      # left 8%: where the jacket wraps round
    rows = np.median(strip, axis=1)
    bg = tuple(int(v) for v in np.median(rows, axis=0))
    noise = float(np.mean(np.abs(strip - rows[:, None, :])))
    zones = _zones(rows) if noise < 16 else None
    stops = [c for _, c in zones] if zones else [bg]

    q = im.quantize(colors=8, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = q.getpalette()
    cols = [(cnt, i, tuple(pal[i * 3:i * 3 + 3])) for cnt, i in q.getcolors()]
    tot = sum(c for c, _, _ in cols)

    ink, ink_i, best = None, None, 0
    for cnt, i, c in cols:
        cr = min(contrast(c, s) for s in stops)
        if cr < 2.6:
            continue
        score = (cnt / tot) ** 0.35 * min(cr, 9)
        if score > best:
            ink, ink_i, best = c, i, score
    if ink is None:
        ink = PAPER if lum(bg) < 0.35 else INK

    accent, best = None, 0
    for cnt, i, c in cols:
        if c == ink:
            continue
        cr = min(contrast(c, s) for s in stops)
        if cr < 2.2:
            continue
        sat = colorsys.rgb_to_hsv(*[v / 255 for v in c])[1]
        score = (cnt / tot) ** 0.3 * (0.4 + sat) * min(cr, 6)
        if score > best:
            accent, best = c, score

    # lettering weight: how much of the ink-coloured area is interior rather than outline
    weight = None
    if ink_i is not None:
        m = np.asarray(q) == ink_i
        share = m.mean()
        if 0.01 < share < 0.35:
            e = m[1:-1, 1:-1] & m[:-2, 1:-1] & m[2:, 1:-1] & m[1:-1, :-2] & m[1:-1, 2:]
            interior = e.sum() / m.sum()
            weight = "light" if interior < 0.22 else ("medium" if interior < 0.45 else "heavy")
    return {"bg": bg, "zones": zones, "ink": ink, "accent": accent or ink, "weight": weight}


# ---- type ------------------------------------------------------------------

@lru_cache(maxsize=None)
def _font(path, size):
    return ImageFont.truetype(path, size)


def _mask(text, path, size, track=0.0):
    """Text as a tight 'L' mask. Drawn from the baseline so no glyph is clipped."""
    f = _font(path, size)
    gap = track * size
    w = int(f.getlength(text) + gap * len(text)) + 2 * size + 8
    m = Image.new("L", (w, size * 3 + 8), 0)
    d = ImageDraw.Draw(m)
    x, base = size, size * 2
    if track:
        for ch in text:
            d.text((x, base), ch, font=f, fill=255, anchor="ls")
            x += f.getlength(ch) + gap
    else:
        d.text((x, base), text, font=f, fill=255, anchor="ls")
    bb = m.getbbox()
    return m.crop(bb) if bb else Image.new("L", (1, 1), 0)


def _fit(text, path, max_len, max_cross, track=0.0, floor=8):
    """The largest setting of `text` that fits max_len x max_cross."""
    lo, hi = floor, max(floor, int(max_cross * 1.7))
    best = _mask(text, path, floor, track)
    while lo <= hi:
        mid = (lo + hi) // 2
        m = _mask(text, path, mid, track)
        if m.width <= max_len and m.height <= max_cross:
            best, lo = m, mid + 1
        else:
            hi = mid - 1
    return best


def _two_lines(words):
    best = None
    for k in range(1, len(words)):
        a, b = " ".join(words[:k]), " ".join(words[k:])
        if best is None or abs(len(a) - len(b)) < abs(len(best[0]) - len(best[1])):
            best = (a, b)
    return best


def surname(authors):
    a = authors[0] if authors else ""
    if "," in a:
        return a.split(",")[0].strip()
    parts = a.split()
    return parts[-1] if parts else ""


# ---- render ----------------------------------------------------------------

def render(book, cover_path, fonts_dir, style=None):
    """-> (flat RGB spine image 1000 px tall, {"bg", "fg", "font"})."""
    style = style or {}
    fonts_dir = Path(fonts_dir)
    bid = book["id"]
    A = analyse(Image.open(cover_path)) if cover_path else {
        "bg": (58, 60, 70), "zones": None, "ink": PAPER, "accent": (200, 190, 160), "weight": None}

    t, h = book["size"]["t_cm"], book["size"]["h_cm"]
    W = max(24, round(H * t / h))

    # background: hand-set colour or blocks, else the cover's edge
    if style.get("zones"):
        zones = [(float(y), _rgb(c)) for y, c in style["zones"]]
    elif style.get("bg"):
        zones = [(0.0, _rgb(style["bg"]))]
    else:
        zones = A["zones"] or [(0.0, A["bg"])]
    arr = np.zeros((H, W, 3), dtype=np.uint8)
    for k, (y, c) in enumerate(zones):
        y1 = zones[k + 1][0] if k + 1 < len(zones) else 1.0
        arr[round(y * H):round(y1 * H)] = c
    img = Image.fromarray(arr)

    def under(box):
        x0, y0, x1, y1 = [int(v) for v in box]
        reg = arr[max(0, y0):max(y0 + 1, y1), max(0, x0):max(x0 + 1, x1)].reshape(-1, 3)
        return tuple(float(v) for v in reg.mean(axis=0))

    def legible(col, box, need):
        """`col`, or near-white / near-black when it would not read on what is under it."""
        u = under(box)
        if contrast(col, u) >= need:
            return col
        return PAPER if lum(u) < 0.35 else INK

    fg = _rgb(style["fg"]) if style.get("fg") else A["ink"]
    accent = _rgb(style["accent"]) if style.get("accent") else (fg if style.get("fg") else A["accent"])

    face = style.get("font")
    if face not in FACES:
        pool = BY_WEIGHT.get(A["weight"]) or sorted(FACES)
        face = pool[int(h01(bid, "font") * len(pool)) % len(pool)]
    file, caps = FACES[face]
    path = str(fonts_dir / file)
    apath = str(fonts_dir / AUTHOR_FACE)
    case = style.get("case") or ("upper" if caps else "asis")
    track = float(style.get("track", 0))

    title = style.get("title") or spine_title(book["title"])
    title = title.upper() if case == "upper" else (title.lower() if case == "lower" else title)
    author = (style.get("author") or surname(book.get("authors") or [])).upper()

    def put(mask, x, y, col, need=2.6):
        col = legible(col, (x, y, x + mask.width, y + mask.height), need)
        img.paste(col, (int(x), int(y)), mask)
        return col

    pad = int(H * 0.045)
    full = W >= 48                        # under about 1.1 cm: title only
    head = zones[1][0] * H if len(zones) > 1 and zones[1][0] <= 0.2 else 0
    footband = zones[-1][0] * H if len(zones) > 1 and zones[-1][0] >= 0.72 else H

    # author: across the foot if it fits at a readable size, else along the spine
    a_mask, a_rot = None, False
    if full and author:
        a_mask = _fit(author, apath, W * 0.84, H * 0.030, 0.04)
        if a_mask.height < H * 0.019:
            a_mask = _fit(author, apath, H * 0.17, W * 0.34, 0.04).rotate(-90, expand=True)
            a_rot = True
    if not full:
        foot = int(H * 0.06)
    elif a_rot:
        foot = int(H * 0.085) + a_mask.height + int(H * 0.03)
    else:
        foot = int(H * 0.16)

    top = max(pad + int(h01(bid, "ty") * 0.04 * H), int(head + 0.03 * H))
    bottom = min(H - foot, int(footband - 0.03 * H))
    words = title.split()
    used_fg = fg

    if W / H > 0.19 and len(words) > 1 and max(len(w) for w in words) <= 6 and not style.get("rotate"):
        y = max(top, int(H * 0.10))      # fat spine, short words: set across, one word per line
        for wd in words:
            m = _fit(wd, path, W * 0.80, H * 0.12, track)
            used_fg = put(m, (W - m.width) // 2, y, fg)
            y += m.height + int(H * 0.014)
    else:
        frac = float(style.get("size") or (0.50 + 0.16 * h01(bid, "size")))
        length = bottom - top - int(H * 0.02)
        m = _fit(title, path, length, W * frac, track)
        if len(words) > 1 and (style.get("lines") == 2 or (m.height < W * 0.30 and W >= 64 and style.get("lines") != 1)):
            # a long title on a fat spine: two lines read better than one small one
            l1, l2 = _two_lines(words)
            m1, m2 = (_fit(s, path, length, W * 0.30, track) for s in (l1, l2))
            gap = int(W * 0.09)
            two = Image.new("L", (max(m1.width, m2.width), m1.height + gap + m2.height), 0)
            two.paste(m1, (0, 0))
            two.paste(m2, (0, m1.height + gap))
            m = two
        r = m.rotate(-90, expand=True)   # reads top to bottom
        used_fg = put(r, (W - r.width) // 2, top, fg)

    if a_mask is not None:
        if a_rot:
            put(a_mask, (W - a_mask.width) // 2, H - int(H * 0.085) - a_mask.height, accent, 2.4)
        else:
            put(a_mask, (W - a_mask.width) // 2, H - int(H * 0.115), accent, 2.4)

    if full and style.get("mark") != "none":
        d = ImageDraw.Draw(img)
        s = int(min(W * 0.34, H * 0.03))
        cx, cy = W // 2, H - int(H * 0.045)
        col = legible(fg, (cx - s // 2, cy - s // 2, cx + s // 2, cy + s // 2), 2.4)
        kind = style.get("mark") or ("ring", "square", "bar")[int(h01(bid, "mark") * 3) % 3]
        if kind == "ring":
            d.ellipse((cx - s // 2, cy - s // 2, cx + s // 2, cy + s // 2), outline=col, width=max(2, s // 8))
        elif kind == "square":
            d.rectangle((cx - s // 2, cy - s // 2, cx + s // 2, cy + s // 2), fill=col)
        else:
            d.rectangle((cx - s // 2, cy - s // 6, cx + s // 2, cy + s // 6), fill=col)

    mid = under((0, top, W, max(top + 1, bottom)))
    return img, {"bg": _hex(mid), "fg": _hex(used_fg), "font": face}


# ---- real spine photos -----------------------------------------------------

def from_photo(path):
    """A photo of a real spine -> upright, trimmed, 1000 px tall RGB image."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    if im.width > im.height:             # shot lying down, top of the book to the left
        im = im.transpose(Image.Transpose.ROTATE_270)
    a = np.asarray(im).astype(int)
    corner = a[0, 0]
    diff = np.abs(a - corner).max(axis=2) > 18
    ys, xs = np.where(diff.any(axis=1))[0], np.where(diff.any(axis=0))[0]
    if len(ys) and len(xs) and (ys[-1] - ys[0]) > 0.3 * im.height and (xs[-1] - xs[0]) > 4:
        im = im.crop((int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1))
    w = max(12, round(im.width * H / im.height))
    return im.resize((w, H), Image.LANCZOS)
