"""Color extraction, analysis, and palette mapping for e-ink display."""

import colorsys
import math
from dataclasses import dataclass
from enum import Enum

import numpy as np
from PIL import Image


class SpineMaterial(Enum):
    LEATHER = "leather"
    CLOTH = "cloth"
    LINEN = "linen"
    MATTE = "matte"


class FontStyle(Enum):
    SERIF_CLASSIC = "serif_classic"
    SERIF_DISPLAY = "serif_display"
    SANS_MODERN = "sans_modern"
    SANS_CONDENSED = "sans_condensed"


class PatternType(Enum):
    DIAGONAL = "diagonal"
    GRADIENT = "gradient"
    CHEVRON = "chevron"
    DIAMOND = "diamond"
    WAVES = "waves"
    MOSAIC = "mosaic"


@dataclass
class ColorWeight:
    """A color with its proportion (0.0–1.0) in the source image."""
    color: tuple[int, int, int]
    weight: float  # proportion of pixels with this color


class TextLayout(Enum):
    PANEL = "panel"        # full pattern + translucent panel behind text
    SPLIT_TOP = "split_top"     # pattern on top, text panel on bottom
    SPLIT_BOTTOM = "split_bottom"  # pattern on bottom, text panel on top


@dataclass
class SpineStyle:
    """Deterministic style derived from cover image analysis."""
    material: SpineMaterial
    pattern: PatternType
    text_layout: TextLayout
    colors: list[ColorWeight]  # colors with proportions from cover
    bg_color: tuple[int, int, int]
    text_color: tuple[int, int, int]
    accent_color: tuple[int, int, int]
    panel_color: tuple[int, int, int]  # solid color for text panel
    font_style: FontStyle
    has_top_band: bool
    has_bottom_band: bool
    has_ruled_lines: bool
    has_border: bool
    warmth: float
    brightness: float


def extract_colors_with_weights(
    image: Image.Image, count: int = 8,
) -> list[ColorWeight]:
    """Extract dominant colors with their proportional weight in the image."""
    small = image.copy()
    small.thumbnail((150, 150))
    try:
        quantized = small.quantize(colors=count, method=Image.Quantize.MEDIANCUT)
    except Exception:
        quantized = small.quantize(colors=count)

    palette = quantized.getpalette()
    if not palette:
        return [ColorWeight((128, 128, 128), 1.0)]

    # Count pixels per palette index
    pixel_data = np.array(quantized)
    total_pixels = pixel_data.size
    num_available = len(palette) // 3

    results = []
    for i in range(min(count, num_available)):
        r, g, b = palette[i * 3], palette[i * 3 + 1], palette[i * 3 + 2]
        pixel_count = int(np.sum(pixel_data == i))
        weight = pixel_count / total_pixels if total_pixels > 0 else 0.0
        if weight > 0.01:  # skip colors under 1%
            results.append(ColorWeight((r, g, b), weight))

    if not results:
        r, g, b = palette[0], palette[1], palette[2]
        return [ColorWeight((r, g, b), 1.0)]

    # Normalize weights to sum to 1.0
    total_weight = sum(cw.weight for cw in results)
    for cw in results:
        cw.weight = cw.weight / total_weight

    # Sort by weight descending
    results.sort(key=lambda cw: cw.weight, reverse=True)
    return results


def _rgb_to_hsv(c: tuple[int, int, int]) -> tuple[float, float, float]:
    return colorsys.rgb_to_hsv(c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)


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


def _color_warmth(c: tuple[int, int, int]) -> float:
    h, s, v = _rgb_to_hsv(c)
    hue_deg = h * 360
    if hue_deg <= 60 or hue_deg >= 300:
        warmth = 1.0
    elif 60 < hue_deg <= 180:
        warmth = max(0.0, 1.0 - (hue_deg - 60) / 120.0)
    elif 180 < hue_deg < 300:
        warmth = max(0.0, (hue_deg - 180) / 120.0)
    else:
        warmth = 0.5
    warmth = 0.5 + (warmth - 0.5) * s
    return warmth


def _darken(c: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, int(x * factor)) for x in c)


def snap_to_eink_palette(
    color: tuple[int, int, int],
    palette: list[tuple[int, int, int]],
) -> tuple[int, int, int]:
    best = palette[0]
    best_dist = float("inf")
    for p in palette:
        dist = math.sqrt(sum((a - b) ** 2 for a, b in zip(color, p)))
        if dist < best_dist:
            best_dist = dist
            best = p
    return best


def pick_text_color_for_bg(bg_color: tuple[int, int, int]) -> tuple[int, int, int]:
    lum = _luminance(bg_color)
    if lum > 0.4:
        return (20, 20, 20)
    return (240, 240, 240)


def pick_accent_text_color(
    bg_color: tuple[int, int, int], accent: tuple[int, int, int],
) -> tuple[int, int, int]:
    accent_ratio = _contrast_ratio(bg_color, accent)
    if accent_ratio > 3.5:
        return accent
    bg_lum = _luminance(bg_color)
    return (20, 20, 20) if bg_lum > 0.4 else (240, 240, 240)


def analyze_cover(
    cover: Image.Image | None,
    seed: int = 0,
    eink_mode: bool = False,
    eink_palette: list[tuple[int, int, int]] | None = None,
) -> SpineStyle:
    """Analyze a cover image and produce a deterministic spine style."""
    import random as rng
    r = rng.Random(seed)

    if cover is None:
        bg = (60, 55, 50)
        return SpineStyle(
            material=SpineMaterial.MATTE,
            pattern=PatternType.GRADIENT,
            text_layout=r.choice(list(TextLayout)),
            colors=[ColorWeight(bg, 1.0)],
            bg_color=bg,
            text_color=(240, 240, 240),
            accent_color=(180, 160, 120),
            panel_color=(45, 40, 38),
            font_style=FontStyle.SANS_MODERN,
            has_top_band=False,
            has_bottom_band=False,
            has_ruled_lines=False,
            has_border=False,
            warmth=0.5,
            brightness=0.5,
        )

    color_weights = extract_colors_with_weights(cover, count=8)
    colors_only = [cw.color for cw in color_weights]

    avg_warmth = sum(_color_warmth(c) * w.weight for c, w in zip(colors_only, color_weights))
    avg_hsv = [_rgb_to_hsv(c) for c in colors_only]
    weights = [cw.weight for cw in color_weights]
    avg_saturation = sum(h[1] * w for h, w in zip(avg_hsv, weights))
    avg_brightness = sum(h[2] * w for h, w in zip(avg_hsv, weights))

    # Material from image characteristics
    raw_bg = color_weights[0].color
    if avg_brightness < 0.35 and avg_saturation < 0.4:
        material = SpineMaterial.LEATHER
    elif avg_brightness > 0.7 and avg_saturation < 0.35:
        material = SpineMaterial.LINEN
    elif avg_saturation > 0.5:
        material = SpineMaterial.CLOTH
    else:
        material = SpineMaterial.MATTE

    # Darken the dominant color slightly for the base
    bg = _darken(raw_bg, 0.75)

    # Accent: highest-contrast color from the palette
    accent = colors_only[1] if len(colors_only) > 1 else (200, 170, 90)
    if material == SpineMaterial.LEATHER:
        accent_ratio = _contrast_ratio(bg, accent)
        if accent_ratio < 2.5:
            accent = (200, 170, 90)

    if eink_mode and eink_palette:
        bg = snap_to_eink_palette(bg, eink_palette)
        accent = snap_to_eink_palette(accent, eink_palette)
        color_weights = [
            ColorWeight(snap_to_eink_palette(cw.color, eink_palette), cw.weight)
            for cw in color_weights
        ]

    # Pattern type — deterministic from seed
    pattern = r.choice(list(PatternType))

    # Text layout — how text sits on the pattern
    text_layout = r.choice(list(TextLayout))

    # Panel color: darkened dominant color for a solid text backdrop
    panel_color = _darken(raw_bg, 0.35)

    # Text color: pick for contrast against the panel
    text_color = pick_accent_text_color(panel_color, accent)

    # Font style
    if material == SpineMaterial.LEATHER:
        font_style = FontStyle.SERIF_CLASSIC
    elif material == SpineMaterial.LINEN:
        font_style = r.choice([FontStyle.SERIF_DISPLAY, FontStyle.SERIF_CLASSIC])
    elif avg_warmth < 0.4:
        font_style = FontStyle.SANS_CONDENSED
    else:
        font_style = r.choice([FontStyle.SANS_MODERN, FontStyle.SERIF_DISPLAY])

    has_top_band = material in (SpineMaterial.LEATHER, SpineMaterial.CLOTH)
    has_bottom_band = material in (SpineMaterial.LEATHER, SpineMaterial.CLOTH)
    has_ruled_lines = material in (SpineMaterial.LEATHER, SpineMaterial.LINEN)
    has_border = material == SpineMaterial.CLOTH and r.random() > 0.5

    return SpineStyle(
        material=material,
        pattern=pattern,
        text_layout=text_layout,
        colors=color_weights,
        bg_color=bg,
        text_color=text_color,
        accent_color=accent,
        panel_color=panel_color,
        font_style=font_style,
        has_top_band=has_top_band,
        has_bottom_band=has_bottom_band,
        has_ruled_lines=has_ruled_lines,
        has_border=has_border,
        warmth=avg_warmth,
        brightness=avg_brightness,
    )
