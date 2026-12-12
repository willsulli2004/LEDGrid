"""Classic LED strip effects, adapted to the grid."""

import math
import random

from ..color import scale
from ..layout import COLS, ROWS
from ..noise import noise3
from . import REF_FPS, pattern


@pattern("breathing", "The chosen colour slowly breathing in and out", uses_color=True)
def breathing(ctx):
    def frame(g, t, dt):
        k = (0.5 - 0.5 * math.cos(t * 2 * math.pi / 4)) ** 2
        g.fill(scale(ctx.color, 0.05 + 0.95 * k))
    return frame


@pattern("wipe", "One colour wipes over the last, from each side in turn", uses_palette=True)
def wipe(ctx):
    def frame(g, t, dt):
        n, p = int(t / 1.5), (t / 1.5) % 1
        new, old = ctx.palette(n * 0.17), ctx.palette((n - 1) * 0.17)
        edge = p * 1.3                                           # finishes early, then holds
        for y in range(ROWS):
            for x in range(COLS):
                along = (x / (COLS - 1), y / (ROWS - 1),
                         1 - x / (COLS - 1), 1 - y / (ROWS - 1))[n % 4]
                g.set(x, y, new if along <= edge else old)
    return frame


@pattern("chase", "Theater chase: marching diagonal lines", uses_color=True)
def chase(ctx):
    def frame(g, t, dt):
        shift = int(t * 6)
        for y in range(ROWS):
            for x in range(COLS):
                g.set(x, y, ctx.color if (x + y - shift) % 3 == 0 else scale(ctx.color, 0.03))
    return frame


@pattern("confetti", "Bright dots popping up and fading", uses_palette=True)
def confetti(ctx):
    def frame(g, t, dt):
        g.fade(0.95 ** (dt * REF_FPS))
        for _ in range(int(dt * 40 + random.random())):
            g.set(random.randrange(COLS), random.randrange(ROWS), ctx.palette(random.random()))
    return frame


@pattern("twinkle", "Stars twinkling in the chosen colour", uses_color=True)
def twinkle(ctx):
    stars = [[(random.uniform(0, 6.28), random.uniform(0.6, 2.2)) for _ in range(COLS)]
             for _ in range(ROWS)]

    def frame(g, t, dt):
        for y in range(ROWS):
            for x in range(COLS):
                phase, rate = stars[y][x]
                g.set(x, y, scale(ctx.color, 0.03 + 0.97 * max(0.0, math.sin(phase + t * rate)) ** 6))
    return frame


_HEART = [
    "..XX...XX..",
    ".XXXX.XXXX.",
    "XXXXXXXXXXX",
    "XXXXXXXXXXX",
    "XXXXXXXXXXX",
    ".XXXXXXXXX.",
    "..XXXXXXX..",
    "...XXXXX...",
    "....XXX....",
    ".....X.....",
]


@pattern("heartbeat", "A red heart beating")
def heartbeat(ctx):
    def frame(g, t, dt):
        p = (t % 1.2) / 1.2
        beat = max(math.exp(-((p - 0.10) / 0.06) ** 2), 0.7 * math.exp(-((p - 0.35) / 0.07) ** 2))
        g.clear()
        for y, row in enumerate(_HEART):
            for x, bit in enumerate(row):
                if bit == "X":
                    g.set(x + 2, y, scale((255, 0, 30), 0.22 + 0.78 * beat))
    return frame


@pattern("equalizer", "Fake music equalizer bars")
def equalizer(ctx):
    levels = [0.0] * COLS
    peaks = [0.0] * COLS

    def frame(g, t, dt):
        g.clear()
        beat = 0.65 + 0.35 * abs(math.sin(t * 3.1))
        for x in range(COLS):
            target = noise3(x * 0.55, t * 2.2, 0) ** 1.4 * 13 * beat
            levels[x] = target if target > levels[x] else max(target, levels[x] - 14 * dt)
            peaks[x] = max(levels[x], peaks[x] - 4 * dt)
            for h in range(min(ROWS, int(levels[x]))):
                c = (0, 255, 40) if h < 5 else (255, 210, 0) if h < 8 else (255, 30, 0)
                g.set(x, ROWS - 1 - h, c)
            g.set(x, ROWS - 1 - min(ROWS - 1, int(peaks[x])), (230, 230, 255))
    return frame
