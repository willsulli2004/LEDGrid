"""Holiday and seasonal patterns."""

import math
import random

from ..color import mix, scale
from ..layout import COLS, ROWS
from ..noise import noise3
from . import pattern

_XMAS = [(255, 0, 0), (0, 200, 30), (255, 255, 255), (255, 170, 0)]   # red, green, white, gold


@pattern("christmas", "Christmas lights twinkling in red, green, white and gold")
def christmas(ctx):
    bulbs = [[(random.choice(_XMAS), random.uniform(0, 6.28), random.uniform(0.8, 2.5))
              for _ in range(COLS)] for _ in range(ROWS)]

    def frame(g, t, dt):
        for y in range(ROWS):
            for x in range(COLS):
                color, phase, rate = bulbs[y][x]
                g.set(x, y, scale(color, 0.12 + 0.88 * max(0.0, math.sin(phase + t * rate)) ** 4))
    return frame


@pattern("candycane", "Red and white candy-cane stripes")
def candycane(ctx):
    def frame(g, t, dt):
        for y in range(ROWS):
            for x in range(COLS):
                p = ((x + y) / 3 - t * 1.2) % 2
                edge = min(p, 2 - p)                             # 0 in a red stripe, 1 in a white
                k = min(1.0, max(0.0, (edge - 0.35) / 0.3))
                g.set(x, y, mix((255, 0, 10), (255, 255, 255), k))
    return frame


_PUMPKIN = [
    ".......GG......",
    "....OOOOOOO....",
    "..OOOOOOOOOOO..",
    ".OOOEEOOOEEOOO.",
    ".OOOEEOOOEEOOO.",
    ".OOOOOOEOOOOOO.",
    ".OOEOOOOOOOEOO.",
    ".OOEEEEEEEEEOO.",
    "..OOOOOOOOOOO..",
    "....OOOOOOO....",
]


@pattern("halloween", "A jack-o'-lantern with a flickering candle inside")
def halloween(ctx):
    def frame(g, t, dt):
        flicker = 0.65 + 0.35 * noise3(t * 4, 0, 0)
        for y, row in enumerate(_PUMPKIN):
            for x, kind in enumerate(row):
                if kind == "O":
                    c = (200, 45, 0)
                elif kind == "E":
                    c = scale((255, 235, 90), flicker)
                elif kind == "G":
                    c = (0, 130, 0)
                else:
                    c = (22, 0, 42)
                g.set(x, y, c)
    return frame


@pattern("july4", "Stars and stripes waving")
def july4(ctx):
    stars = {(x, y): random.uniform(0, 6.28) for y in range(5) for x in range(6) if (x + y) % 2 == 0}

    def frame(g, t, dt):
        for y in range(ROWS):
            for x in range(COLS):
                wave = 0.8 + 0.2 * math.sin(x * 0.6 + y * 0.3 - t * 3)
                if x < 6 and y < 5:
                    c = (0, 30, 200)
                    if (x, y) in stars:
                        c = mix(c, (255, 255, 255), 0.5 + 0.5 * math.sin(stars[(x, y)] + t * 2))
                else:
                    c = (255, 0, 20) if y % 2 == 0 else (255, 255, 255)
                g.set(x, y, scale(c, wave))
    return frame
