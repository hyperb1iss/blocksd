#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = ["fonttools[woff]", "uharfbuzz"]
# ///
"""Draw the blocksd logo, icons, and repository card.

Writes SVG masters with outlined lettering to docs/public/brand and exports the
PNGs with rsvg-convert. Lettering comes from the Inter files the dashboard
bundles, so run `just install-web` first.
"""

from __future__ import annotations

import io
import math
import subprocess
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parent.parent
FONT = ROOT / "web/node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2"
OUT = ROOT / "docs/public/brand"
DASHBOARD_MARK = ROOT / "web/src/assets/mark.svg"
FAVICONS = (ROOT / "web/public/favicon.svg", ROOT / "docs/public/favicon.svg")
TRAY_ICON = ROOT / "src/blocksd/tray/blocksd.svg"

PURPLE, CYAN, WHITE = "#e135ff", "#80ffea", "#f8f8f2"
VOID, EDGE, OFF = "#0a0812", "#6a5c96", "#221c34"
VIOLET, BLACK_KEY = "#7a1aaa", "#120e1c"
# SilkCircuit's light theme, for the same marks on white.
DEEP_PURPLE, DEEP_TEAL = "#7e2bd5", "#007f8e"


def num(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


def rect(x: float, y: float, w: float, h: float, r: float, fill: str, extra: str = "") -> str:
    return (
        f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" '
        f'rx="{num(r)}" fill="{fill}"{extra}/>'
    )


def mix(a: str, b: str, amount: float) -> str:
    t = max(0.0, min(1.0, amount))
    pairs = ((int(a[i : i + 2], 16), int(b[i : i + 2], 16)) for i in (1, 3, 5))
    return "#" + "".join(f"{round(p + (q - p) * t):02x}" for p, q in pairs)


def place(body: str, x: float, y: float, scale: float = 1) -> str:
    return f'<g transform="translate({num(x)} {num(y)}) scale({num(scale)})">{body}</g>'


def svg(width: float, height: float, body: str, left: float = 0, top: float = 0) -> str:
    view = f"{num(left)} {num(top)} {num(width)} {num(height)}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}">'
        f"<title>blocksd</title>{body}</svg>\n"
    )


def text(words: list[tuple[str, str]], size: float, weight: int, tracking: float = 0) -> tuple:
    """Outline colored runs of Inter. Returns the paths and their width; y=0 is the baseline."""
    font = instantiateVariableFont(TTFont(FONT), {"wght": weight})
    font.flavor = None
    data = io.BytesIO()
    font.save(data)
    shaper = hb.Font(hb.Face(data.getvalue()))
    glyphs, order = font.getGlyphSet(), font.getGlyphOrder()
    scale, x = size / font["head"].unitsPerEm, 0.0
    colors = [color for run, color in words for _ in run]
    buffer = hb.Buffer()
    buffer.add_str("".join(run for run, _ in words))
    buffer.guess_segment_properties()
    hb.shape(shaper, buffer, {"kern": True, "liga": False, "calt": False})
    paths: dict[str, list[str]] = {}
    for info, position in zip(buffer.glyph_infos, buffer.glyph_positions, strict=True):
        pen = SVGPathPen(glyphs, ntos=num)
        offset = x + position.x_offset * scale
        glyphs[order[info.codepoint]].draw(TransformPen(pen, (scale, 0, 0, -scale, offset, 0)))
        paths.setdefault(colors[info.cluster], []).append(pen.getCommands())
        x += position.x_advance * scale + tracking * size
    body = "".join(f'<path fill="{color}" d="{"".join(d)}"/>' for color, d in paths.items())
    return body, x - tracking * size


PAD, SEAM = 13.0, 2.0
STEM = 19.0
PITCH = PAD + SEAM
MARK_HEIGHT = PITCH * 6 - SEAM
BOWL = PITCH * 4 - SEAM
JOIN = 4.0
MARK_WIDTH = STEM + JOIN + BOWL


def mark(stem: str = CYAN, bowl: str = PURPLE) -> str:
    """Two blocks joined at their DNA pins, spelling the letter b."""
    left, top = STEM + JOIN, PITCH * 2
    outer, inner = 6.0, 1.6
    parts = [rect(0, 0, STEM, MARK_HEIGHT, outer, stem)]
    for row in (0, 3):
        for pin in (-2.6, 2.6):
            y = top + row * PITCH + PAD / 2 + pin
            parts.append(rect(STEM - 1, y - 1.3, JOIN + 2, 2.6, 0, stem))
    for row in range(4):
        for column in range(4):
            if row in (1, 2) and column in (1, 2):
                continue
            x, y = left + column * PITCH, top + row * PITCH
            corners = [
                outer if (row, column) == corner else inner
                for corner in ((0, 0), (0, 3), (3, 3), (3, 0))
            ]
            parts.append(rounded(x, y, PAD, PAD, corners, bowl))
    return "".join(parts)


def rounded(x: float, y: float, w: float, h: float, corners: list[float], fill: str) -> str:
    a, b, c, d = corners
    return (
        f'<path fill="{fill}" d="M{num(x + a)} {num(y)}H{num(x + w - b)}'
        f"a{num(b)} {num(b)} 0 0 1 {num(b)} {num(b)}V{num(y + h - c)}"
        f"a{num(c)} {num(c)} 0 0 1 {num(-c)} {num(c)}H{num(x + d)}"
        f"a{num(d)} {num(d)} 0 0 1 {num(-d)} {num(-d)}V{num(y + a)}"
        f'a{num(a)} {num(a)} 0 0 1 {num(a)} {num(-a)}z"/>'
    )


def small_body() -> str:
    """The mark for 16 to 32 pixels: whole-pixel bars and a solid bowl."""
    return (
        rect(7, 5, 6, 22, 2, CYAN)
        + rect(13, 15, 1, 2, 0, CYAN)
        + rect(13, 23, 1, 2, 0, CYAN)
        + '<path fill="#e135ff" fill-rule="evenodd" d="M16 13h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2'
        'h-8a2 2 0 0 1-2-2V15a2 2 0 0 1 2-2zm2 4v6h4v-6z"/>'
    )


def small_mark(size: float) -> str:
    return place(rect(0, 0, 32, 32, 7, VOID) + small_body(), 0, 0, size / 32)


def tray_icon() -> str:
    """The small mark on a tighter tile, which keeps cyan visible on a light panel."""
    left, top, size = 4, 3, 26
    return svg(size, size, rect(left, top, size, size, 5, VOID) + small_body(), left, top)


def logo(stem: str, bowl: str) -> str:
    height = 100.0
    word, width = text([("blocks", stem), ("d", bowl)], 92, 750, -0.035)
    total = MARK_WIDTH + 30 + width
    margin = 6.0
    body = place(mark(stem, bowl), margin, (height - MARK_HEIGHT) / 2)
    baseline = (height + MARK_HEIGHT) / 2
    return svg(total + margin * 2, height, body + place(word, margin + MARK_WIDTH + 30, baseline))


def light(behind: float) -> str:
    """The dashboard's light: a cyan front, then purple cooling to violet. Unlit ahead of it."""
    if behind < 0:
        return OFF
    if behind < 1:
        return CYAN
    return mix(PURPLE, VIOLET, (behind - 3) / 6)


def lightpad() -> str:
    inset, grid = 0.17, 15
    pitch = (2 - inset * 2) / grid
    size = pitch * 0.76
    parts = [rect(0.02, 0.02, 1.96, 1.96, 0.1, VOID, f' stroke="{EDGE}" stroke-width=".014"')]
    for column in range(grid):
        crest = round(7.2 + 3.7 * math.cos(math.pi * column / 11))
        for row in range(grid):
            below = row - crest
            color = light(below) if below < 3 else mix(PURPLE, OFF, (below - 1) / 6)
            x, y = inset + column * pitch, inset + row * pitch
            parts.append(rect(x + pitch * 0.12, y + pitch * 0.12, size, size, size * 0.2, color))
    return "".join(parts)


def lumi(front: float) -> str:
    left, top, bottom = 0.16, 0.44, 2.84
    pitch = (6 - left * 2) / 14
    parts = [rect(0.02, 0.02, 5.96, 2.96, 0.1, VOID, f' stroke="{CYAN}" stroke-width=".018"')]
    for button in range(3):
        parts.append(
            f'<circle cx="{num(0.26 + button * 0.3)}" cy=".24" r=".075" fill="none" '
            f'stroke="{mix(OFF, PURPLE, 0.7)}" stroke-width=".022"/>'
        )
    for key in range(14):
        x = left + key * pitch + 0.02
        color = light(front - key)
        corners = [0.02, 0.02, 0.07, 0.07]
        parts.append(rounded(x, top, pitch - 0.04, bottom - top, corners, color))
    width, height = pitch * 0.62, (bottom - top) * 0.6
    for key in range(13):
        if key % 7 in (2, 6):
            continue
        x = left + (key + 1) * pitch - width / 2
        parts.append(rect(x - 0.035, top - 0.01, width + 0.07, height + 0.045, 0, VOID))
        color = mix(BLACK_KEY, light(front - key - 0.5), 0.38)
        parts.append(rounded(x, top, width, height, [0.02, 0.02, 0.05, 0.05], color))
    return "".join(parts)


def card() -> str:
    width, height, unit = 1280, 640, 158
    dots = (
        '<pattern id="d" width="24" height="24" patternUnits="userSpaceOnUse">'
        '<circle cx="12" cy="12" r="1" fill="#221e32"/></pattern>'
    )
    x, y = 72, 288
    pins = "".join(
        rect(x + unit * 2 - 9, y + unit * at + pin - 2.5, 24, 5, 0, CYAN)
        for at in (0.5, 1.5)
        for pin in (-9, 9)
    )
    word, _ = text([("blocks", CYAN), ("d", PURPLE)], 132, 750, -0.035)
    line, _ = text([("keeps ROLI Blocks alive on Linux, macOS, and Windows", WHITE)], 33, 500)
    scale = 1.2
    return svg(
        width,
        height,
        f"<defs>{dots}</defs>"
        + rect(0, 0, width, height, 0, VOID)
        + rect(0, 0, width, height, 0, "url(#d)")
        + place(mark(), x, 62, scale)
        + place(word, x + MARK_WIDTH * scale + 38, 62 + MARK_HEIGHT * scale)
        + place(line, x + 2, 236)
        + place(lightpad(), x, y, unit)
        + place(lumi(9.6), x + unit * 2 + 6, y, unit)
        + pins,
    )


def square(size: float, radius: float) -> str:
    scale = size * 0.6 / MARK_HEIGHT
    x, y = (size - MARK_WIDTH * scale) / 2, (size - MARK_HEIGHT * scale) / 2
    return svg(size, size, rect(0, 0, size, size, radius, VOID) + place(mark(), x, y, scale))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    masters = {
        "mark": svg(MARK_WIDTH, MARK_HEIGHT, mark()),
        "mark-light": svg(MARK_WIDTH, MARK_HEIGHT, mark(DEEP_TEAL, DEEP_PURPLE)),
        "logo-dark": logo(CYAN, PURPLE),
        "logo-light": logo(DEEP_TEAL, DEEP_PURPLE),
        "icon": square(512, 112),
        "repo-card": card(),
    }
    for name, content in masters.items():
        (OUT / f"{name}.svg").write_text(content)
    DASHBOARD_MARK.write_text(masters["mark"])
    for path in FAVICONS:
        path.write_text(svg(32, 32, small_mark(32)))
    TRAY_ICON.write_text(tray_icon())
    exports = {
        "repo-card": (1280, "repo-card.png"),
        "icon": (512, "icon.png"),
    }
    for name, (width, target) in exports.items():
        source = OUT / f"{name}.svg"
        subprocess.run(["rsvg-convert", "-w", str(width), source, "-o", OUT / target], check=True)


if __name__ == "__main__":
    main()
