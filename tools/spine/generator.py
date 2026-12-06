"""Book spine image generator (vendored from github.com/rahutchinson/shelfink src/spine).

Style is deterministically derived from each book's cover art:
  cover → extract colors + proportions → pick pattern type
        → render muted background pattern using colors at same ratios
        → sample background to pick best text color
        → overlay text, decorations, depth
"""

from __future__ import annotations

import hashlib
import logging
import math
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .colors import (
    ColorWeight,
    FontStyle,
    PatternType,
    SpineMaterial,
    SpineStyle,
    TextLayout,
    analyze_cover,
)
from .genre import detect_genre

log = logging.getLogger(__name__)


from dataclasses import dataclass, field


@dataclass
class Book:
    id: int | str
    title: str
    authors: list[str]
    tags: list[str] | None = None
    file_size: int = 0

# ── Font paths by style ──────────────────────────────────────────────

FONT_MAP: dict[FontStyle, dict[str, list[str]]] = {
    FontStyle.SERIF_CLASSIC: {
        "title": [
            "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        ],
        "author": [
            "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        ],
    },
    FontStyle.SERIF_DISPLAY: {
        "title": [
            "/usr/share/fonts/truetype/noto/NotoSerifDisplay-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        ],
        "author": [
            "/usr/share/fonts/truetype/noto/NotoSerifDisplay-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
        ],
    },
    FontStyle.SANS_MODERN: {
        "title": [
            "/usr/share/fonts/truetype/noto/NotoSansDisplay-Bold.ttf",
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ],
        "author": [
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ],
    },
    FontStyle.SANS_CONDENSED: {
        "title": [
            "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf",
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-C.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ],
        "author": [
            "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Regular.ttf",
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-L.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ],
    },
}


def _load_font(style: FontStyle, role: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for fp in FONT_MAP.get(style, FONT_MAP[FontStyle.SANS_MODERN]).get(role, []):
        if Path(fp).exists():
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def _book_seed(book: Book) -> int:
    h = hashlib.md5(f"{book.id}:{book.title}".encode()).hexdigest()
    return int(h[:8], 16)


# ── Color helpers ─────────────────────────────────────────────────────

def _luminance(c: tuple[int, int, int]) -> float:
    r, g, b = (x / 255.0 for x in c)
    r = r / 12.92 if r <= 0.03928 else ((r + 0.055) / 1.055) ** 2.4
    g = g / 12.92 if g <= 0.03928 else ((g + 0.055) / 1.055) ** 2.4
    b = b / 12.92 if b <= 0.03928 else ((b + 0.055) / 1.055) ** 2.4
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    l1, l2 = _luminance(c1), _luminance(c2)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def _sample_avg_color(img: Image.Image, x: int, y: int, w: int, h: int) -> tuple[int, int, int]:
    """Sample the average color in a region of the image."""
    region = img.crop((
        max(0, x), max(0, y),
        min(img.width, x + w), min(img.height, y + h),
    ))
    arr = np.array(region)
    avg = arr.mean(axis=(0, 1)).astype(int)
    return (int(avg[0]), int(avg[1]), int(avg[2]))


def _best_text_color(
    bg_avg: tuple[int, int, int],
    accent: tuple[int, int, int],
) -> tuple[int, int, int]:
    """Pick the best text color for a given background.

    Tries: white, near-white, black, near-black, cream, accent.
    Returns the one with best contrast.
    """
    candidates = [
        (255, 255, 255),    # white
        (240, 235, 220),    # cream
        (220, 210, 190),    # warm off-white
        (200, 200, 210),    # cool off-white
        (15, 15, 15),       # near-black
        (40, 35, 30),       # warm dark
        (30, 35, 50),       # cool dark
        accent,
    ]
    best = candidates[0]
    best_ratio = 0.0
    for c in candidates:
        ratio = _contrast_ratio(bg_avg, c)
        if ratio > best_ratio:
            best_ratio = ratio
            best = c
    return best


# ── Text rendering ────────────────────────────────────────────────────

def _wrap_text(text: str, font, max_width: int) -> list[str]:
    words = text.split()
    lines, current = [], ""
    for word in words:
        test = f"{current} {word}".strip()
        if (font.getbbox(test)[2] - font.getbbox(test)[0]) <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [text]


def _render_text_block(
    text: str, font, color: tuple[int, int, int],
    max_text_width: int, max_lines: int = 3, line_spacing: int = 4,
    font_style: FontStyle | None = None, font_role: str = "title",
    min_font_size: int = 9,
    max_cross: int | None = None,
) -> Image.Image:
    """max_cross: the most the stacked lines may measure across the spine."""
    def block_h(f, n):
        bb = f.getbbox("Aygjpq|")
        return (bb[3] - bb[1]) * n + line_spacing * (n - 1)

    lines = _wrap_text(text, font, max_text_width)

    # Shrink the font until the text fits in max_lines and across the spine
    current_size = getattr(font, 'size', 0)
    while font_style is not None and current_size > min_font_size and (
        len(lines) > max_lines or (max_cross and block_h(font, min(len(lines), max_lines)) > max_cross)
    ):
        current_size -= 1
        font = _load_font(font_style, font_role, current_size)
        lines = _wrap_text(text, font, max_text_width)
    # still too wide across: drop lines
    while max_cross and max_lines > 1 and len(lines) > 1 and block_h(font, min(len(lines), max_lines)) > max_cross:
        max_lines = min(max_lines, len(lines)) - 1

    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        if len(last) > 18:
            lines[-1] = last[:18] + "..."

    # Use a reference string with ascenders and descenders to get consistent
    # line height — getbbox on individual lines can vary and clip descenders.
    ref_bbox = font.getbbox("Aygjpq|")
    line_h = ref_bbox[3] - ref_bbox[1]  # full height including descenders
    top_offset = ref_bbox[1]  # negative offset from origin to top of glyphs

    line_widths = []
    for line in lines:
        bbox = font.getbbox(line)
        line_widths.append(bbox[2] - bbox[0])

    total_h = line_h * len(lines) + line_spacing * (len(lines) - 1)
    max_w = max(line_widths) if line_widths else 10
    pad = 4

    img = Image.new("RGBA", (max_w + pad, total_h + pad), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    y = pad // 2
    for i, line in enumerate(lines):
        x = (max_w - line_widths[i]) // 2 + pad // 2
        # Offset by -top_offset so the glyph top aligns with y
        draw.text((x, y - top_offset), line, font=font, fill=color)
        y += line_h + line_spacing
    return img


# ── Pattern generation ────────────────────────────────────────────────

def _generate_pattern(
    width: int,
    height: int,
    style: SpineStyle,
    seed: int,
) -> Image.Image:
    """Generate a patterned background using cover colors at their proportional rates,
    then mute it for readability."""
    cw_list = style.colors
    if not cw_list:
        return Image.new("RGB", (width, height), style.bg_color)

    colors = np.array([cw.color for cw in cw_list], dtype=np.uint8)
    weights = np.array([cw.weight for cw in cw_list], dtype=np.float64)
    rng = np.random.default_rng(seed)

    pattern = style.pattern
    arr = np.zeros((height, width, 3), dtype=np.uint8)
    ys = np.arange(height)[:, np.newaxis]
    xs = np.arange(width)[np.newaxis, :]

    if pattern == PatternType.DIAGONAL:
        # Diagonal bands at ~30° angle
        total = width + height
        cumulative = np.cumsum(weights)
        thresholds = (cumulative * total).astype(int)
        pos = xs + ys
        for i in range(len(colors)):
            lo = 0 if i == 0 else thresholds[i - 1]
            hi = thresholds[i]
            arr[(pos >= lo) & (pos < hi)] = colors[i]
        arr[pos >= thresholds[-1]] = colors[-1]

    elif pattern == PatternType.GRADIENT:
        # Smooth vertical gradient blending through colors
        cumulative = np.concatenate([[0], np.cumsum(weights)])
        y_norm = np.linspace(0, 1, height)
        for y_idx in range(height):
            t = y_norm[y_idx]
            for i in range(len(weights)):
                if t <= cumulative[i + 1] or i == len(weights) - 1:
                    seg_start, seg_end = cumulative[i], cumulative[i + 1]
                    seg_len = seg_end - seg_start
                    local_t = (t - seg_start) / seg_len if seg_len > 0 else 0.5
                    next_i = min(i + 1, len(colors) - 1)
                    c = colors[i].astype(np.float64) * (1 - local_t * 0.5) + \
                        colors[next_i].astype(np.float64) * (local_t * 0.5)
                    arr[y_idx, :] = c.astype(np.uint8)
                    break

    elif pattern == PatternType.CHEVRON:
        # V-shaped herringbone bands
        total = height
        cumulative = np.cumsum(weights)
        thresholds = (cumulative * total).astype(int)
        center_x = width // 2
        pos = (ys + np.abs(xs - center_x) * 2) % total
        for i in range(len(colors)):
            lo = 0 if i == 0 else thresholds[i - 1]
            hi = thresholds[i]
            arr[(pos >= lo) & (pos < hi)] = colors[i]

    elif pattern == PatternType.DIAMOND:
        # Repeating diamond/argyle pattern
        center_x = width // 2
        center_y = height // 2
        # Diamond distance from center, tiled
        tile_h = max(40, height // 4)
        dx = np.abs(xs - center_x)
        dy = np.abs(ys % tile_h - tile_h // 2)
        dist = (dx * 2 + dy)  # diamond metric
        total = int(dist.max()) + 1
        cumulative = np.cumsum(weights)
        thresholds = (cumulative * total).astype(int)
        for i in range(len(colors)):
            lo = 0 if i == 0 else thresholds[i - 1]
            hi = thresholds[i]
            arr[(dist >= lo) & (dist < hi)] = colors[i]
        arr[dist >= thresholds[-1]] = colors[-1]

    elif pattern == PatternType.WAVES:
        # Sinusoidal waves — colors flow in wave bands
        amplitude = width * 0.3
        period = height * 0.15
        cumulative = np.cumsum(weights)
        total = width + int(amplitude * 2)
        thresholds = (cumulative * total).astype(int)

        wave_offset = (amplitude * np.sin(ys.astype(np.float64) * 2 * np.pi / period)).astype(int)
        pos = xs + wave_offset + int(amplitude)

        for i in range(len(colors)):
            lo = 0 if i == 0 else thresholds[i - 1]
            hi = thresholds[i]
            arr[(pos >= lo) & (pos < hi)] = colors[i]
        arr[pos >= thresholds[-1]] = colors[-1]

    elif pattern == PatternType.MOSAIC:
        # Irregular mosaic — Voronoi-like cells colored proportionally
        n_cells = max(8, int(len(colors) * 3))
        cell_xs = rng.integers(0, width, size=n_cells)
        cell_ys = rng.integers(0, height, size=n_cells)

        # Assign each cell a color based on weights
        cell_colors_idx = []
        cumulative = np.cumsum(weights)
        for ci in range(n_cells):
            t = ci / n_cells
            color_idx = 0
            for k, threshold in enumerate(cumulative):
                if t <= threshold:
                    color_idx = k
                    break
            else:
                color_idx = len(colors) - 1
            cell_colors_idx.append(color_idx)

        # For each pixel, find nearest cell (Manhattan distance for speed)
        # Process in blocks for speed
        for cy_idx in range(n_cells):
            cx, cy = int(cell_xs[cy_idx]), int(cell_ys[cy_idx])
            # Will be overwritten by closer cells below
            pass

        # Vectorized nearest-cell assignment
        best_dist = np.full((height, width), np.inf, dtype=np.float32)
        best_cell = np.zeros((height, width), dtype=np.int32)
        for ci in range(n_cells):
            cx, cy = int(cell_xs[ci]), int(cell_ys[ci])
            dist = np.abs(xs - cx).astype(np.float32) + np.abs(ys - cy).astype(np.float32)
            closer = dist < best_dist
            best_dist[closer] = dist[closer]
            best_cell[closer] = ci

        for ci in range(n_cells):
            mask = best_cell == ci
            arr[mask] = colors[cell_colors_idx[ci]]

    # Subtle noise
    noise = rng.integers(-6, 7, size=(height, width, 1), dtype=np.int16)
    arr = np.clip(arr.astype(np.int16) + noise, 0, 255).astype(np.uint8)

    img = Image.fromarray(arr, "RGB")
    img = img.filter(ImageFilter.GaussianBlur(radius=2))

    # Keep pattern vivid — muting is now handled by panels/split layout
    saturator = ImageEnhance.Color(img)
    img = saturator.enhance(0.7)  # slight desaturation for cohesion

    return img


# ── Decorative elements ──────────────────────────────────────────────

def _draw_decorations(
    draw: ImageDraw.ImageDraw, width: int, height: int, style: SpineStyle,
):
    accent = style.accent_color
    text_c = style.text_color

    if style.has_top_band:
        band_h = 14
        draw.rectangle([0, 0, width - 1, band_h], fill=accent)
        draw.line([(3, band_h - 1), (width - 4, band_h - 1)], fill=text_c, width=1)

    if style.has_bottom_band:
        band_h = 10
        draw.rectangle([0, height - band_h, width - 1, height - 1], fill=accent)
        draw.line([(3, height - band_h + 1), (width - 4, height - band_h + 1)], fill=text_c, width=1)

    if style.has_ruled_lines:
        rule_y_top = 40 if style.has_top_band else 24
        rule_y_bot = height - (40 if style.has_bottom_band else 24)
        margin = max(8, width // 5)
        for dy in (0, 2):
            draw.line([(margin, rule_y_top + dy), (width - margin, rule_y_top + dy)], fill=accent, width=1)
            draw.line([(margin, rule_y_bot + dy), (width - margin, rule_y_bot + dy)], fill=accent, width=1)

    if style.has_border:
        draw.rectangle([5, 5, width - 6, height - 6], outline=accent, width=1)


# ── Material texture overlays ────────────────────────────────────────

def _apply_material_texture(
    spine: Image.Image, material: SpineMaterial, seed: int,
) -> Image.Image:
    """Overlay a subtle material texture based on spine material type."""
    w, h = spine.size
    rng = np.random.default_rng(seed + 999)

    if material == SpineMaterial.LEATHER:
        # Leather: irregular pebbled grain
        noise = rng.integers(-12, 13, size=(h, w), dtype=np.int16)
        # Cluster the noise to simulate leather grain
        grain = Image.fromarray(np.clip(noise + 128, 0, 255).astype(np.uint8), "L")
        grain = grain.filter(ImageFilter.GaussianBlur(radius=1.2))
        grain = grain.filter(ImageFilter.DETAIL)
        grain_arr = np.array(grain).astype(np.float32) - 128.0
        grain_arr *= 0.12  # subtle

    elif material == SpineMaterial.CLOTH:
        # Cloth: regular crosshatch weave
        arr = np.zeros((h, w), dtype=np.float32)
        # Horizontal threads
        for y in range(h):
            if y % 4 < 2:
                arr[y, :] += 6
            else:
                arr[y, :] -= 6
        # Vertical threads
        for x in range(w):
            if x % 4 < 2:
                arr[:, x] += 4
            else:
                arr[:, x] -= 4
        # Add slight irregularity
        arr += rng.integers(-3, 4, size=(h, w), dtype=np.int16).astype(np.float32)
        grain_arr = arr * 0.15

    elif material == SpineMaterial.LINEN:
        # Linen: fine horizontal fibers with vertical noise
        arr = np.zeros((h, w), dtype=np.float32)
        for y in range(h):
            fiber = math.sin(y * 1.8) * 5 + math.sin(y * 4.3) * 2
            arr[y, :] = fiber
        # Slight vertical variation
        v_noise = rng.integers(-4, 5, size=(1, w), dtype=np.int16).astype(np.float32)
        arr += np.broadcast_to(v_noise, (h, w))
        arr += rng.integers(-2, 3, size=(h, w), dtype=np.int16).astype(np.float32)
        grain_arr = arr * 0.12

    else:  # MATTE
        # Matte: very subtle smooth noise
        noise = rng.integers(-5, 6, size=(h, w), dtype=np.int16).astype(np.float32)
        grain = Image.fromarray(np.clip(noise + 128, 0, 255).astype(np.uint8), "L")
        grain = grain.filter(ImageFilter.GaussianBlur(radius=2))
        grain_arr = (np.array(grain).astype(np.float32) - 128.0) * 0.08

    # Apply texture to all channels
    spine_arr = np.array(spine).astype(np.float32)
    for c in range(3):
        spine_arr[:, :, c] += grain_arr
    spine_arr = np.clip(spine_arr, 0, 255).astype(np.uint8)
    return Image.fromarray(spine_arr, "RGB")


# ── Curved 3D depth shading ─────────────────────────────────────────

def _add_spine_depth(spine: Image.Image) -> Image.Image:
    """Apply cylindrical shading to simulate a curved spine surface."""
    w, h = spine.size

    # Build curved brightness profile across the width (vectorized)
    xs = np.arange(w, dtype=np.float32) / max(w - 1, 1)
    curve = np.cos((xs - 0.35) * math.pi * 0.9)
    curve = np.clip(curve, -1.0, 1.0)

    # Separate into highlight and shadow
    highlight_alpha = np.where(curve > 0, curve * 30, 0).astype(np.uint8)
    shadow_alpha = np.where(curve < 0, np.abs(curve) * 65, 0).astype(np.uint8)

    # Build RGBA overlay array
    overlay_arr = np.zeros((h, w, 4), dtype=np.uint8)

    # Apply highlight (white) and shadow (black)
    # Shadow regions: RGB stays 0, alpha = shadow_alpha
    # Highlight regions: RGB = 255, alpha = highlight_alpha
    highlight_mask = curve > 0
    shadow_mask = curve < 0

    overlay_arr[:, highlight_mask, 0] = 255
    overlay_arr[:, highlight_mask, 1] = 255
    overlay_arr[:, highlight_mask, 2] = 255
    overlay_arr[:, highlight_mask, 3] = highlight_alpha[highlight_mask]

    overlay_arr[:, shadow_mask, 3] = shadow_alpha[shadow_mask]

    # Stronger shadow at left edge (spine crease)
    edge = min(5, w)
    for i in range(edge):
        t = 1 - i / edge
        extra = int(t * t * 90)
        overlay_arr[:, i, :3] = 0
        overlay_arr[:, i, 3] = np.clip(
            overlay_arr[:, i, 3].astype(np.int16) + extra, 0, 255
        ).astype(np.uint8)

    # Subtle catch-light at right edge
    for i in range(min(3, w)):
        t = 1 - i / 3
        alpha = int(t * 25)
        x = w - 1 - i
        overlay_arr[:, x, :3] = 255
        overlay_arr[:, x, 3] = np.maximum(overlay_arr[:, x, 3], alpha)

    overlay = Image.fromarray(overlay_arr, "RGBA")
    result = Image.alpha_composite(spine.convert("RGBA"), overlay)
    return result.convert("RGB")


# ── Rounded top/bottom edges ────────────────────────────────────────

def _round_spine_edges(spine: Image.Image, radius: int = 6) -> Image.Image:
    """Round the top and bottom edges of the spine with highlight/shadow."""
    w, h = spine.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Top edge: darken with curved falloff + bright highlight line
    for y in range(radius):
        t = y / radius
        # Ease-in curve
        curve = 1.0 - t * t
        alpha = int(curve * 80)
        draw.line([(0, y), (w - 1, y)], fill=(0, 0, 0, alpha))

    # Top highlight line (light catching the rounded edge)
    draw.line([(2, 0), (w - 3, 0)], fill=(255, 255, 255, 50))
    draw.line([(1, 1), (w - 2, 1)], fill=(255, 255, 255, 30))

    # Bottom edge: shadow underneath
    for y in range(radius):
        t = y / radius
        curve = 1.0 - t * t
        alpha = int(curve * 100)
        draw.line([(0, h - 1 - y), (w - 1, h - 1 - y)], fill=(0, 0, 0, alpha))

    # Bottom highlight (secondary catch light from shelf)
    draw.line([(2, h - 1), (w - 3, h - 1)], fill=(255, 255, 255, 25))

    result = Image.alpha_composite(spine.convert("RGBA"), overlay)
    return result.convert("RGB")


# ── Main spine renderer ──────────────────────────────────────────────

def generate_single_spine(
    book: Book,
    cover: Image.Image | None,
    width: int,
    height: int,
    eink_mode: bool = False,
    eink_palette: list[tuple[int, int, int]] | None = None,
) -> Image.Image:
    seed = _book_seed(book)
    style = analyze_cover(cover, seed=seed, eink_mode=eink_mode, eink_palette=eink_palette)

    # Pattern background
    spine = _generate_pattern(width, height, style, seed)

    # ── Apply text layout ──
    layout = style.text_layout
    panel_color = style.panel_color
    text_color = style.text_color

    # Split point for top/bottom layouts (pattern gets ~40%, text panel ~60%)
    split_y = int(height * 0.4)

    if layout == TextLayout.SPLIT_TOP:
        # Pattern on top, solid panel on bottom for text
        panel_rect = Image.new("RGB", (width, height - split_y), panel_color)
        spine.paste(panel_rect, (0, split_y))
        text_region_top = split_y
        text_region_bot = height
    elif layout == TextLayout.SPLIT_BOTTOM:
        # Pattern on bottom, solid panel on top for text
        panel_rect = Image.new("RGB", (width, split_y), panel_color)
        spine.paste(panel_rect, (0, 0))
        text_region_top = 0
        text_region_bot = split_y
    else:
        # PANEL mode — full pattern, panel overlays added later
        text_region_top = 0
        text_region_bot = height

    text_center_x = width // 2

    draw = ImageDraw.Draw(spine)

    # Decorations (bands, rules)
    _draw_decorations(draw, width, height, style)

    # ── Layout proportions ──
    top_margin = 18 if style.has_top_band else 12
    bot_margin = 14 if style.has_bottom_band else 12
    if style.has_ruled_lines:
        top_margin += 34
        bot_margin += 30

    # For split layouts, text lives in the panel region only
    if layout == TextLayout.SPLIT_TOP:
        text_top = max(text_region_top, text_region_top + 8)
        text_bot = text_region_bot - 8
    elif layout == TextLayout.SPLIT_BOTTOM:
        text_top = max(text_region_top + 8, top_margin)
        text_bot = text_region_bot - 8
    else:
        text_top = top_margin
        text_bot = height - bot_margin

    usable_h = text_bot - text_top
    gap = max(8, int(usable_h * 0.04))
    title_zone = int(usable_h * 0.55)
    genre_zone = int(usable_h * 0.10)
    author_zone = int(usable_h * 0.20)

    # Font sizes scale with spine width
    title_size = max(14, min(24, int(width * 0.15)))
    author_size = max(10, min(14, int(width * 0.085)))
    genre_size = max(8, min(11, int(width * 0.065)))

    title_font = _load_font(style.font_style, "title", title_size)
    author_font = _load_font(style.font_style, "author", author_size)
    genre_font = _load_font(style.font_style, "author", genre_size)

    # For split layouts, text color is against the panel; for PANEL mode, against the panel overlay
    title_color = text_color
    author_color = text_color

    # Genre: prefer accent if readable against panel
    if _contrast_ratio(panel_color, style.accent_color) > 3.0:
        genre_color = style.accent_color
    else:
        genre_color = text_color

    # ── Render text blocks ──
    title_img = _render_text_block(
        book.title, title_font, title_color,
        max_text_width=title_zone, max_lines=4, line_spacing=5,
        font_style=style.font_style, font_role="title", min_font_size=10,
        max_cross=width - 12,
    )
    rotated_title = title_img.rotate(-90, expand=True)

    genre_info = None  # genre glyphs need an emoji font; use the diamond separator
    rotated_genre = None
    if genre_info:
        symbol, label = genre_info
        genre_img = _render_text_block(
            f"{symbol} {label}", genre_font, genre_color,
            max_text_width=genre_zone, max_lines=1, line_spacing=0,
        )
        rotated_genre = genre_img.rotate(-90, expand=True)

    author_text = ", ".join(book.authors)
    author_img = _render_text_block(
        author_text, author_font, author_color,
        max_text_width=author_zone, max_lines=2, line_spacing=3,
        font_style=style.font_style, font_role="author", min_font_size=8,
        max_cross=width - 12,
    )
    rotated_author = author_img.rotate(-90, expand=True)

    # ── PANEL mode: draw semi-transparent panel behind text areas ──
    if layout == TextLayout.PANEL:
        overlay = Image.new("RGBA", spine.size, (0, 0, 0, 0))
        panel_draw = ImageDraw.Draw(overlay)

        # Calculate bounding boxes for text with padding
        pad_x = 6
        pad_y = 4

        rt_w, rt_h = rotated_title.size
        tx = text_center_x - rt_w // 2
        ty = text_top + (title_zone - rt_h) // 2
        ty = max(text_top, ty)
        panel_draw.rounded_rectangle(
            [tx - pad_x, ty - pad_y, tx + rt_w + pad_x, ty + rt_h + pad_y],
            radius=4,
            fill=(*panel_color, 190),
        )

        ra_w, ra_h = rotated_author.size
        author_y = text_bot - author_zone
        ax = text_center_x - ra_w // 2
        ay = author_y + (author_zone - ra_h) // 2
        panel_draw.rounded_rectangle(
            [ax - pad_x, ay - pad_y, ax + ra_w + pad_x, ay + ra_h + pad_y],
            radius=4,
            fill=(*panel_color, 190),
        )

        genre_y = text_top + title_zone + gap
        if rotated_genre:
            rg_w, rg_h = rotated_genre.size
            gx = text_center_x - rg_w // 2
            gy = genre_y + (genre_zone - rg_h) // 2
            panel_draw.rounded_rectangle(
                [gx - pad_x, gy - pad_y, gx + rg_w + pad_x, gy + rg_h + pad_y],
                radius=4,
                fill=(*panel_color, 160),
            )

        # Composite the panel overlay onto the spine
        spine = Image.alpha_composite(spine.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(spine)

    # ── Paste text ──
    rt_w, rt_h = rotated_title.size
    tx = text_center_x - rt_w // 2
    ty = text_top + (title_zone - rt_h) // 2
    ty = max(text_top, ty)
    spine.paste(rotated_title, (tx, ty), rotated_title)

    genre_y = text_top + title_zone + gap
    if rotated_genre:
        rg_w, rg_h = rotated_genre.size
        gx = text_center_x - rg_w // 2
        gy = genre_y + (genre_zone - rg_h) // 2
        spine.paste(rotated_genre, (gx, gy), rotated_genre)
    else:
        # Small diamond separator
        mid_y = genre_y + genre_zone // 2
        d = max(2, width // 30)
        draw = ImageDraw.Draw(spine)
        draw.polygon([
            (text_center_x, mid_y - d), (text_center_x + d, mid_y),
            (text_center_x, mid_y + d), (text_center_x - d, mid_y),
        ], fill=style.accent_color)

    author_y = text_bot - author_zone
    ra_w, ra_h = rotated_author.size
    ax = text_center_x - ra_w // 2
    ay = author_y + (author_zone - ra_h) // 2
    spine.paste(rotated_author, (ax, ay), rotated_author)

    # Finishing: texture → depth → rounded edges
    spine = _apply_material_texture(spine, style.material, seed)
    spine = _add_spine_depth(spine)
    spine = _round_spine_edges(spine)
    return spine


# ── Wood-grain shelf background ──────────────────────────────────────

def _smoothnoise(width: int, height: int, rng: np.random.Generator) -> np.ndarray:
    """Generate smooth noise by interpolating a coarse random grid."""
    # Coarse grid
    cx, cy = max(2, width // 16), max(2, height // 16)
    coarse = rng.random((cy + 2, cx + 2)).astype(np.float32)

    # Bilinear upscale to full resolution
    xs = np.linspace(0, cx, width, endpoint=False)
    ys = np.linspace(0, cy, height, endpoint=False)
    x0 = xs.astype(int)
    y0 = ys.astype(int)
    xf = (xs - x0).reshape(1, -1)
    yf = (ys - y0).reshape(-1, 1)

    top = coarse[y0][:, x0] * (1 - xf) + coarse[y0][:, x0 + 1] * xf
    bot = coarse[y0 + 1][:, x0] * (1 - xf) + coarse[y0 + 1][:, x0 + 1] * xf
    return top * (1 - yf) + bot * yf


def _generate_wood_background(width: int, height: int, seed: int = 42) -> Image.Image:
    """Generate a realistic warm wood-grain texture."""
    rng = np.random.default_rng(seed)

    arr = np.zeros((height, width, 3), dtype=np.float32)

    # Rich walnut wood tones
    base = np.array([72, 48, 28], dtype=np.float32)

    # Fill base color
    arr[:] = base

    # Layered noise at different scales for natural variation
    noise1 = _smoothnoise(width, height, rng) * 18 - 9      # broad variation
    noise2 = _smoothnoise(width, height, rng) * 10 - 5      # medium detail
    fine_noise = rng.integers(-3, 4, size=(height, width), dtype=np.int16).astype(np.float32)

    # Horizontal grain — multiple overlapping frequencies with slight warp
    warp = _smoothnoise(width, height, rng) * 6  # subtle y-offset per pixel
    ys = np.arange(height, dtype=np.float32).reshape(-1, 1) + warp

    grain = (
        np.sin(ys * 0.08) * 10
        + np.sin(ys * 0.19 + 1.3) * 6
        + np.sin(ys * 0.47 + 0.7) * 3
        + np.sin(ys * 1.1) * 1.5
    )

    # Combine all layers
    combined = grain + noise1 + noise2 + fine_noise

    arr[:, :, 0] += combined * 1.0
    arr[:, :, 1] += combined * 0.72
    arr[:, :, 2] += combined * 0.45

    # Occasional darker streaks (heartwood/sapwood boundary)
    n_streaks = rng.integers(1, 4)
    for _ in range(n_streaks):
        streak_y = rng.integers(0, height)
        streak_w = rng.integers(3, 8)
        y_lo = max(0, streak_y - streak_w)
        y_hi = min(height, streak_y + streak_w)
        for y in range(y_lo, y_hi):
            dist = abs(y - streak_y) / streak_w
            darken = (1 - dist) * 15
            arr[y, :, 0] -= darken
            arr[y, :, 1] -= darken * 0.8
            arr[y, :, 2] -= darken * 0.6

    arr = np.clip(arr, 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, "RGB")
    img = img.filter(ImageFilter.GaussianBlur(radius=0.8))
    return img


# ── Shelf lip (top and bottom edge) ─────────────────────────────────

def _draw_shelf_lip(shelf: Image.Image) -> Image.Image:
    """Add a wooden shelf lip at the bottom for realism."""
    w, h = shelf.size
    lip_h = 12
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Bottom lip — lighter wood face
    lip_top = h - lip_h
    for y in range(lip_h):
        t = y / lip_h
        # Start lighter (face of shelf) then shadow underneath
        r = int(95 - t * 30)
        g = int(65 - t * 22)
        b = int(38 - t * 15)
        alpha = 220
        draw.line([(0, lip_top + y), (w - 1, lip_top + y)], fill=(r, g, b, alpha))

    # Highlight line at the top edge of the lip
    draw.line([(0, lip_top), (w - 1, lip_top)], fill=(110, 78, 48, 200))
    draw.line([(0, lip_top + 1), (w - 1, lip_top + 1)], fill=(55, 38, 22, 120))

    # Top shadow — books sit slightly recessed
    for y in range(6):
        alpha = int(70 * (1 - y / 6))
        draw.line([(0, y), (w - 1, y)], fill=(0, 0, 0, alpha))

    result = Image.alpha_composite(shelf.convert("RGBA"), overlay)
    return result.convert("RGB")


# ── Page-edge texture between spines ────────────────────────────────

def _draw_page_edges(
    shelf: Image.Image, x: int, gap_w: int, height: int, seed: int = 0,
) -> Image.Image:
    """Draw realistic page-edge strips in the gap between spines."""
    rng = np.random.default_rng(seed)
    edge_w = max(2, gap_w)

    arr = np.zeros((height, edge_w, 4), dtype=np.uint8)

    # Base cream pages
    for ey in range(height):
        # Slight irregular page lines
        base = 225 + int(math.sin(ey * 0.7) * 3)
        jitter = rng.integers(-2, 3)
        shade = max(200, min(240, base + jitter))
        arr[ey, :, 0] = shade          # R
        arr[ey, :, 1] = shade - 10     # G (slightly warm)
        arr[ey, :, 2] = shade - 20     # B
        arr[ey, :, 3] = 240            # A

    # Vertical shadow at left and right edges (spine overlap)
    for i in range(min(2, edge_w)):
        darken = 50 - i * 20
        arr[:, i, :3] = np.clip(arr[:, i, :3].astype(np.int16) - darken, 0, 255).astype(np.uint8)
        arr[:, edge_w - 1 - i, :3] = np.clip(
            arr[:, edge_w - 1 - i, :3].astype(np.int16) - darken, 0, 255
        ).astype(np.uint8)

    overlay = Image.fromarray(arr, "RGBA")
    shelf_rgba = shelf.convert("RGBA")
    shelf_rgba.paste(overlay, (x, 0), overlay)
    return shelf_rgba.convert("RGB")


# ── Shelf composition ────────────────────────────────────────────────

def _spine_width_from_file_size(
    file_size: int, base_width: int, min_w: int, max_w: int,
) -> int:
    """Map file size to spine width. Bigger books get thicker spines."""
    if file_size <= 0:
        return base_width
    # Typical epub: 200KB (short) to 3MB+ (long)
    # Map log(size) to a 0.6–1.4 multiplier
    size_kb = file_size / 1024
    # log scale: ~200KB → 0.7x, ~600KB → 1.0x, ~2MB → 1.3x
    log_size = math.log(max(size_kb, 50))  # ~3.9 to ~7.6
    log_min, log_max = math.log(50), math.log(3000)
    t = (log_size - log_min) / (log_max - log_min)  # 0.0–1.0
    t = max(0.0, min(1.0, t))
    multiplier = 0.6 + t * 0.8  # 0.6–1.4
    w = int(base_width * multiplier)
    return max(min_w, min(max_w, w))


def generate_shelf_image(
    books: list[Book],
    covers: list[Image.Image | None],
    config: Config,
    eink_mode: bool = False,
) -> Image.Image:
    display_w = config.display.width
    display_h = config.display.height
    num_spines = len(books)
    palette = config.spine.eink_palette if eink_mode else None
    min_w = config.spine.min_spine_width
    max_w = config.spine.max_spine_width

    if num_spines == 0:
        return Image.new("RGB", (display_w, display_h), (255, 255, 255))

    base_width = display_w // num_spines

    # Calculate widths from file sizes
    raw_widths = []
    for book in books:
        w = _spine_width_from_file_size(book.file_size, base_width, min_w, max_w)
        raw_widths.append(w)

    # Scale widths to fill display exactly
    total_raw = sum(raw_widths)
    if total_raw > 0:
        widths = [max(min_w, int(w * display_w / total_raw)) for w in raw_widths]
    else:
        widths = [base_width] * num_spines

    # Fix rounding — give remainder to the widest spine
    diff = display_w - sum(widths)
    if diff != 0:
        widest_idx = widths.index(max(widths))
        widths[widest_idx] += diff

    # Wood-grain background
    shelf = _generate_wood_background(display_w, display_h)

    # Render and place spines with gaps for page edges
    page_edge_w = 3  # pixels of visible "pages" between spines
    x = 0
    for i, (book, cover) in enumerate(zip(books, covers)):
        # Shrink spine slightly to leave room for page edges
        spine_w = widths[i] - page_edge_w if i < num_spines - 1 else widths[i]
        spine_w = max(min_w, spine_w)

        spine = generate_single_spine(
            book, cover, spine_w, display_h,
            eink_mode=eink_mode, eink_palette=palette,
        )
        shelf.paste(spine, (x, 0))

        # Page edges visible in the gap
        if i < num_spines - 1:
            shelf = _draw_page_edges(shelf, x + spine_w, page_edge_w, display_h, seed=i)

        # Shadow at spine boundaries for depth
        if i > 0:
            shadow = Image.new("RGBA", (10, display_h), (0, 0, 0, 0))
            sd = ImageDraw.Draw(shadow)
            for j in range(10):
                alpha = int(80 * (1 - j / 10) ** 1.5)
                sd.line([(j, 0), (j, display_h)], fill=(0, 0, 0, alpha))
            shelf_rgba = shelf.convert("RGBA")
            shelf_rgba.paste(shadow, (x - 5, 0), shadow)
            shelf = shelf_rgba.convert("RGB")

        x += widths[i]

    # Shelf lip at bottom
    shelf = _draw_shelf_lip(shelf)

    return shelf


def generate_and_save(
    books: list[Book],
    covers: list[Image.Image | None],
    config: Config,
    output_path: Path | None = None,
    eink_mode: bool = False,
) -> Path:
    config.output_dir.mkdir(parents=True, exist_ok=True)
    if output_path is None:
        output_path = config.output_dir / "shelf.png"

    shelf = generate_shelf_image(books, covers, config, eink_mode=eink_mode)
    shelf.save(output_path, "PNG")
    log.info("Saved shelf image to %s", output_path)
    return output_path
