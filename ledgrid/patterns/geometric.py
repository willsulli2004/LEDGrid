"""Geometric patterns."""

import math
import random

from ..color import contrast, mix, scale
from ..layout import COLS, ROWS
from ..noise import noise3
from . import pattern

CX, CY = (COLS - 1) / 2, (ROWS - 1) / 2
TAU = 2 * math.pi


@pattern("spiral", "Two spiral arms turning around the centre", uses_palette=True)
def spiral(ctx):
    def frame(g, t, dt):
        for y in range(ROWS):
            for x in range(COLS):
                a = math.atan2(y - CY, x - CX)
                r = math.hypot(x - CX, y - CY)
                band = 0.5 + 0.5 * math.sin(2 * a + r * 0.8 - t * 3)
                g.set(x, y, scale(ctx.palette(r * 0.07 - t * 0.1), 0.08 + 0.92 * band * band))
    return frame


@pattern("radar", "Radar sweep with blips")
def radar(ctx):
    blips = [[random.uniform(0, TAU), random.uniform(2, 6)] for _ in range(3)]
    st = {"turn": 0}

    def frame(g, t, dt):
        sweep = t * 2.2
        if int(sweep / TAU) != st["turn"]:                       # once a turn, move one blip
            st["turn"] = int(sweep / TAU)
            blips[st["turn"] % 3] = [random.uniform(0, TAU), random.uniform(2, 6)]
        for y in range(ROWS):
            for x in range(COLS):
                r = math.hypot(x - CX, y - CY)
                behind = (sweep - math.atan2(y - CY, x - CX)) % TAU
                k = math.exp(-behind * 1.4)
                ring = 22 if abs(r - 4) < 0.5 else 0
                g.set(x, y, (0, 255 * k + ring, 50 * k))
        for a, r in blips:
            k = math.exp(-((sweep - a) % TAU) * 0.7)
            g.add(int(round(CX + math.cos(a) * r)), int(round(CY + math.sin(a) * r)),
                  (255 * k, 120 * k, 60 * k))
    return frame


@pattern("kaleidoscope", "Mirrored drifting colour", uses_palette=True)
def kaleidoscope(ctx):
    def frame(g, t, dt):
        for y in range(ROWS // 2):
            for x in range(COLS // 2 + 1):
                n = noise3(x * 0.35, y * 0.35, t * 0.4)
                shade = noise3(x * 0.5 + 20, y * 0.5, t * 0.6)
                c = scale(ctx.palette(n * 1.5 + t * 0.05), 0.15 + 0.85 * shade)
                for px, py in ((x, y), (COLS - 1 - x, y), (x, ROWS - 1 - y),
                               (COLS - 1 - x, ROWS - 1 - y)):
                    g.set(px, py, c)
    return frame


@pattern("flow", "Smooth flowing colour (Perlin-style noise)", uses_palette=True)
def flow(ctx):
    def frame(g, t, dt):
        for y in range(ROWS):
            for x in range(COLS):
                g.set(x, y, ctx.palette(noise3(x * 0.2 + t * 0.3, y * 0.2, t * 0.15) * 2))
    return frame


@pattern("pulse", "Rings pulsing out from the centre", uses_palette=True)
def pulse(ctx):
    def frame(g, t, dt):
        for y in range(ROWS):
            for x in range(COLS):
                r = math.hypot(x - CX, y - CY)
                v = 0.5 + 0.5 * math.sin(r * 1.2 - t * 4)
                g.set(x, y, scale(ctx.palette(r * 0.06 - t * 0.1), v * v))
    return frame


@pattern("wheel", "Rotating colour wheel", uses_palette=True)
def wheel(ctx):
    def frame(g, t, dt):
        for y in range(ROWS):
            for x in range(COLS):
                g.set(x, y, ctx.palette(math.atan2(y - CY, x - CX) / TAU + t * 0.2))
    return frame


@pattern("checker", "Checkerboard that grows, shrinks and swaps", uses_color=True)
def checker(ctx):
    def frame(g, t, dt):
        size = 2.6 + 1.4 * math.sin(t * 0.5)
        swap = 0.5 + 0.5 * math.sin(t * 1.3)                     # blends the two colours over
        a, b = ctx.color, contrast(ctx.color)
        first, second = mix(a, b, swap), mix(b, a, swap)
        for y in range(ROWS):
            for x in range(COLS):
                even = (math.floor((x - CX) / size + 0.5) + math.floor((y - CY) / size + 0.5)) % 2
                g.set(x, y, first if even else second)
    return frame
