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
import math
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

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

def photo_color(img):
    """The typical colour of a photographed spine (shown before the image loads
    and on the edges of the pulled-out book)."""
    px = list(img.convert("RGB").resize((8, 48)).getdata())
    return "#%02x%02x%02x" % tuple(sorted(c[i] for c in px)[len(px) // 2] for i in range(3))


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

class PhotoError(Exception):
    """A spine photo the build cannot use as it is."""


def _longest_run(flags, bridge=0):
    """(start, end) of the longest run of True in a 1-D array, bridging gaps of
    up to `bridge`; None when there is none."""
    best, start, gap, last = None, None, 0, None
    for i, f in enumerate(list(flags) + [False] * (bridge + 1)):
        if f:
            if start is None:
                start = i
            last, gap = i, 0
        elif start is not None:
            gap += 1
            if gap > bridge:
                if best is None or last - start > best[1] - best[0]:
                    best = (start, last + 1)
                start = None
    return best


def _background(a):
    """Model the plain surface around the spine. -> (fg mask, strong mask) or None.

    The background is a plane fitted to the outer ring of the photo (so an even
    lighting falloff is fine) and the tolerance comes from the ring's own noise.
    """
    hh, ww = a.shape[:2]
    m = max(2, round(min(hh, ww) * 0.035))
    ring = np.zeros((hh, ww), bool)
    ring[:m] = ring[-m:] = True
    ring[:, :m] = ring[:, -m:] = True
    yy, xx = np.mgrid[0:hh, 0:ww]
    A = np.stack([np.ones(hh * ww), xx.ravel() / ww, yy.ravel() / hh], axis=1)
    use = ring.ravel().copy()
    flat = a.reshape(-1, 3)
    for _ in range(3):                    # fit, drop what is not background, fit again
        coef = np.linalg.lstsq(A[use], flat[use], rcond=None)[0]
        res = np.abs(flat - A @ coef).max(axis=1)
        sigma = 1.4826 * np.median(res[use]) + 0.5
        keep = ring.ravel() & (res < 3.5 * sigma + 6)
        if keep.sum() < 0.4 * ring.sum():
            return None                   # the ring is not one plain surface
        use = keep
    tol = max(22.0, 5.0 * sigma)
    return (res > tol).reshape(hh, ww), (res > 2 * tol).reshape(hh, ww)


def _despeckle(fg):
    """Drop specks of one or two pixels (sensor noise, dust on the table)."""
    im = Image.fromarray(fg.astype(np.uint8) * 255).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    return np.asarray(im) > 0


def _span_fill(m, axis):
    """Fill each line of a mask between its first and last True along `axis`."""
    fwd = np.maximum.accumulate(m, axis=axis)
    back = np.flip(np.maximum.accumulate(np.flip(m, axis=axis), axis=axis), axis=axis)
    return fwd & back


def _box(fg):
    """The spine as one solid upright block of "not background", or None.

    Lettering or bands on the spine that happen to match the table are holes in
    the block, not the end of it: the block is filled between its outer edges
    before it is judged. -> (x0, y0, x1, y1, filled); `filled` says holes had to
    be filled, which the title on a photo already cropped to the spine can also
    look like, so the caller decides which it is."""
    hh, ww = fg.shape
    fg = _despeckle(fg)
    cols = _longest_run(fg.mean(axis=0) > 0.3, bridge=ww // 100)
    if not cols:
        return None
    c0, c1 = cols
    solid = np.zeros_like(fg)
    solid[:, c0:c1] = _span_fill(fg[:, c0:c1], 0)        # bands across the spine
    rows = _longest_run(solid[:, c0:c1].mean(axis=1) > 0.5, bridge=hh // 100)
    if not rows:
        return None
    y0, y1 = rows
    m = max(2, ww // 50)
    a, b = max(0, c0 - m), min(ww, c1 + m)
    solid[y0:y1, a:b] |= _span_fill(fg[y0:y1, a:b], 1)   # lettering
    cols = _longest_run(solid[y0:y1].mean(axis=0) > 0.6, bridge=ww // 100)
    if not cols:
        return None
    x0, x1 = cols
    if (y1 - y0) < 0.3 * hh or (x1 - x0) < 4:
        return None
    raw = fg[y0:y1, x0:x1]
    if raw.mean() >= 0.82:                # a plain solid block
        return x0, y0, x1, y1, False
    if solid[y0:y1, x0:x1].mean() < 0.9:
        return None
    # holes were filled: accept only with two straight long edges
    tol = max(2, round(0.03 * (x1 - x0)))
    has = raw.any(axis=1)
    if has.mean() < 0.6:
        return None
    left = raw.argmax(axis=1)
    right = raw.shape[1] - 1 - raw[:, ::-1].argmax(axis=1)
    straight = min((has & (left <= tol)).mean(), (has & (right >= raw.shape[1] - 1 - tol)).mean())
    return (x0, y0, x1, y1, True) if straight >= 0.6 else None


def _skew(fg, box):
    """Degrees the spine's long edges are off vertical (positive = top leans right)."""
    x0, y0, x1, y1 = box
    pad = max(3, (x1 - x0))
    lo, hi = max(0, x0 - pad), min(fg.shape[1], x1 + pad)
    ys = np.arange(y0 + (y1 - y0) // 10, y1 - (y1 - y0) // 10)
    if len(ys) < 20:
        return 0.0
    sub = fg[ys, lo:hi]
    ok = sub.any(axis=1)
    if ok.sum() < 20:
        return 0.0
    left = sub.argmax(axis=1)[ok]
    right = (sub.shape[1] - 1 - sub[:, ::-1].argmax(axis=1))[ok]
    slope = np.median([np.polyfit(ys[ok], e, 1)[0] for e in (left, right)])
    return float(np.degrees(np.arctan(-slope)))


def find_spine(im, expect=None):
    """Where the spine is in a photo taken against a plain background.

    -> (image, box). `image` is `im`, turned straight if the book was a little
    crooked; `box` is (x0, y0, x1, y1) in its pixels, or None when there is no
    plain background around a solid block: the photo is already cropped to the
    spine and is used whole.

    A real spine is a solid rectangle of "not background", give or take
    lettering that matches the table. `expect` is the width / height the spine
    should have (from the page count), used to tell that from the title of an
    already-cropped photo. Raises
    PhotoError when a block is found but there is more of the book outside it
    (a white spine with a red band on a white table, say): guessing there
    would give the book the wrong thickness.
    """
    k = max(1, max(im.size) // 600)
    for attempt in range(2):
        small = im.reduce(k) if k > 1 else im
        got = _background(np.asarray(small).astype(float))
        if got is None:
            return im, None
        fg, strong = got
        box = _box(fg)
        if box is None:
            return im, None
        filled, box = box[4], box[:4]
        if filled:
            # a spine whose lettering matches the table, or the lettering of a photo that is
            # already cropped? The shape the book should have decides; without it, how much
            # of the photo the block takes.
            x0, y0, x1, y1 = box
            hh, ww = fg.shape
            if expect:
                if abs(math.log(ww / hh / expect)) <= abs(math.log((x1 - x0) / (y1 - y0) / expect)):
                    return im, None
            elif (x1 - x0) >= 0.45 * ww:
                return im, None
        deg = _skew(fg, box) if attempt == 0 else 0.0
        if 0.25 < abs(deg) < 10:          # straighten and look again
            fill = tuple(int(v) for v in np.median(np.asarray(small)[~fg], axis=0))
            im = im.rotate(deg, resample=Image.BICUBIC, fillcolor=fill)
            continue
        break
    x0, y0, x1, y1 = box
    hh, ww = fg.shape
    if (x1 - x0) > 0.97 * ww and (y1 - y0) > 0.97 * hh:
        return im, None                   # nothing to trim
    mx, my = round(ww * 0.04) + 2, round(hh * 0.03) + 2
    outside = strong.copy()
    outside[max(0, y0 - my):y1 + my, max(0, x0 - mx):x1 + mx] = False
    if outside.sum() > max(40, 0.006 * (x1 - x0) * (y1 - y0)):
        raise PhotoError("cannot tell the spine from the background (use a plain background "
                         "that contrasts with the spine, or crop the photo to the spine and add -raw to its name)")
    return im, (int(x0 * k) + k, int(y0 * k) + k, min(im.width, int(x1 * k)) - k, min(im.height, int(y1 * k)) - k)


def from_photo(path, trim=True, expect=None):
    """A photo of a real spine -> upright, 1000 px tall RGB image.

    With `trim`, a plain background around the spine is cut away (find_spine);
    a photo already cropped to the spine is left exactly as it is. Raises
    PhotoError when the photo cannot be used.
    """
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    if im.width > im.height:             # shot lying down, top of the book to the left
        im = im.transpose(Image.Transpose.ROTATE_270)
    if trim:
        im, box = find_spine(im, expect)
        if box:
            im = im.crop(box)
    if im.width >= im.height:
        raise PhotoError("the spine could not be found in the photo; crop it to the spine by hand")
    w = max(12, round(im.width * H / im.height))
    return im.resize((w, H), Image.LANCZOS)
