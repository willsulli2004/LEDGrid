"""Colour palettes shared by the patterns.

A palette is a loop of colours. Patterns get a sampler through `ctx.palette`:
ctx.palette(pos) returns the colour at pos, where pos wraps around every 1.0.
The palette is picked in Home Assistant, so patterns that use it are marked
uses_palette=True.
"""

from typing import Callable

from .color import RGB, hsv, mix

# None = the full colour wheel.
PALETTES: dict[str, list[RGB] | None] = {
    "rainbow": None,
    "fire": [(120, 0, 0), (255, 60, 0), (255, 160, 0), (255, 230, 120)],
    "lava": [(90, 0, 0), (220, 20, 0), (255, 120, 0), (255, 220, 60)],
    "ocean": [(0, 20, 120), (0, 90, 200), (0, 200, 200), (180, 255, 240)],
    "forest": [(0, 60, 10), (20, 160, 30), (140, 220, 40), (230, 200, 60)],
    "sunset": [(60, 0, 90), (200, 20, 90), (255, 100, 20), (255, 200, 60)],
    "ice": [(0, 40, 160), (60, 160, 255), (200, 240, 255), (255, 255, 255)],
    "party": [(255, 0, 140), (255, 220, 0), (0, 220, 255), (140, 0, 255)],
    "pastel": [(255, 170, 190), (255, 230, 170), (170, 255, 200), (170, 200, 255), (220, 170, 255)],
    "christmas": [(220, 0, 0), (0, 170, 30), (255, 255, 255), (255, 180, 0)],
    "halloween": [(255, 90, 0), (120, 0, 180), (40, 200, 0)],
    "usa": [(220, 0, 30), (255, 255, 255), (0, 40, 200)],
}


def sampler(name: str) -> Callable[[float], RGB]:
    stops = PALETTES[name]
    if stops is None:
        return hsv
    n = len(stops)

    def sample(pos: float) -> RGB:
        p = (pos % 1.0) * n
        i = int(p) % n
        return mix(stops[i], stops[(i + 1) % n], p - i)
    return sample
