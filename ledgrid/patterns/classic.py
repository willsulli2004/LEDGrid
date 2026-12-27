"""The first eight patterns, from the original patterns.py."""

import math
import random

from ..color import mix, scale
from ..layout import COLS, ROWS
from . import REF_FPS, pattern


@pattern("rainbow", "Diagonal colour wave (a rainbow with the rainbow palette)", uses_palette=True)
def rainbow_wave(ctx):
    def frame(g, t, dt):
        for y in range(ROWS):
            for x in range(COLS):
                g.set(x, y, ctx.palette((x + y) / 25 + t * 0.15))
    return frame


@pattern("plasma", "Slow swirling plasma", uses_palette=True)
def plasma(ctx):
    def frame(g, t, dt):
        cx = 7 + 4 * math.sin(t * 0.4)
        cy = 4.5 + 3 * math.cos(t * 0.3)
        for y in range(ROWS):
            for x in range(COLS):
                v = (math.sin(x * 0.45 + t)
                     + math.sin(y * 0.6 - t * 1.3)
                     + math.sin((x + y) * 0.3 + t * 0.7)
                     + math.sin(math.hypot(x - cx, y - cy) * 0.7 - t))
                g.set(x, y, ctx.palette(v / 8 + t * 0.05))
    return frame


def _heat_color(h):
    if h < 85:
        return (h * 3, 0, 0)
    if h < 170:
        return (255, (h - 85) * 3, 0)
    return (255, 255, (h - 170) * 3)


@pattern("fire", "Flames rising from the bottom row")
def fire(ctx):
    heat = [[0] * COLS for _ in range(ROWS)]
    st = {"acc": 0.0}

    def frame(g, t, dt):
        st["acc"] += dt
        if st["acc"] >= 1 / 20:            # flame simulation at ~20 steps/sec
            st["acc"] = 0.0
            for x in range(COLS):          # bottom row = fuel
                heat[ROWS - 1][x] = (random.randint(170, 255) if random.random() > 0.15
                                     else random.randint(60, 140))
            for y in range(ROWS - 1):      # each row pulls heat from the row below
                for x in range(COLS):
                    sx = min(COLS - 1, max(0, x + random.randint(-1, 1)))
                    heat[y][x] = max(0, heat[y + 1][sx] - random.randint(0, 45))
        for y in range(ROWS):
            for x in range(COLS):
                g.set(x, y, _heat_color(heat[y][x]))
    return frame


@pattern("matrix", "Green digital rain")
def matrix_rain(ctx):
    def new_drop():
        return {"y": random.uniform(-8, 0), "v": random.uniform(5, 12)}
    drops = [new_drop() for _ in range(COLS)]

    def frame(g, t, dt):
        g.fade(0.9 ** (dt * REF_FPS))
        for x, d in enumerate(drops):
            d["y"] += d["v"] * dt
            yi = int(d["y"])
            g.set(x, yi - 1, (0, 220, 40))       # just-passed cell turns green
            g.set(x, yi, (170, 255, 170))        # bright head
            if d["y"] > ROWS + random.uniform(0, 6):
                drops[x] = new_drop()
    return frame


@pattern("ripples", "Coloured rings spreading from random points", uses_palette=True)
def ripples(ctx):
    rings = []
    st = {"next": 0.0}
    life = 2.5

    def frame(g, t, dt):
        if t >= st["next"]:
            rings.append((random.uniform(0, COLS - 1), random.uniform(0, ROWS - 1),
                          t, random.random()))
            st["next"] = t + random.uniform(0.4, 1.1)
        rings[:] = [r for r in rings if t - r[2] < life]
        g.clear()
        for cx, cy, t0, hue in rings:
            age = t - t0
            radius = age * 6
            color = ctx.palette(hue)
            fade = 1 - age / life
            for y in range(ROWS):
                for x in range(COLS):
                    d = math.hypot(x - cx, y - cy)
                    k = math.exp(-((d - radius) ** 2) / 0.9) * fade
                    if k > 0.01:
                        g.add(x, y, scale(color, k))
    return frame


@pattern("life", "Conway's Game of Life, reseeded when it gets stuck", uses_palette=True)
def life(ctx):
    st = {}

    def seed():
        st["cells"] = [[random.random() < 0.35 for _ in range(COLS)] for _ in range(ROWS)]
        st["age"] = [[0] * COLS for _ in range(ROWS)]
        st["acc"] = 0.0
        st["gen"] = 0
        st["hist"] = []
        st["hue"] = random.random()
    seed()

    def step():
        cells, age = st["cells"], st["age"]
        new = [[False] * COLS for _ in range(ROWS)]
        for y in range(ROWS):
            for x in range(COLS):
                n = sum(cells[(y + dy) % ROWS][(x + dx) % COLS]
                        for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx)
                alive = n == 3 or (cells[y][x] and n == 2)
                new[y][x] = alive
                age[y][x] = age[y][x] + 1 if alive and cells[y][x] else 0
        key = tuple(tuple(r) for r in new)
        st["gen"] += 1
        if key in st["hist"] or st["gen"] > 250 or not any(any(r) for r in new):
            seed()                         # stuck, looping, or dead -> reseed
        else:
            st["cells"] = new
            st["hist"] = (st["hist"] + [key])[-4:]

    def frame(g, t, dt):
        st["acc"] += dt
        if st["acc"] >= 0.15:
            st["acc"] = 0.0
            step()
        g.fade(0.8 ** (dt * REF_FPS))      # dying cells leave a short glow
        for y in range(ROWS):
            for x in range(COLS):
                if st["cells"][y][x]:
                    g.set(x, y, ctx.palette(st["hue"] + min(st["age"][y][x], 20) * 0.025))
    return frame


@pattern("sparkle", "Pastel sparkles that fade out", uses_palette=True)
def sparkle(ctx):
    def frame(g, t, dt):
        g.fade(0.93 ** (dt * REF_FPS))
        for _ in range(int(dt * 30 + random.random())):   # ~30 new sparkles/sec
            g.set(random.randrange(COLS), random.randrange(ROWS),
                  mix(ctx.palette(random.random()), (255, 255, 255), 0.5))
    return frame


@pattern("comets", "Two comets chasing each other with glowing tails", uses_palette=True)
def comets(ctx):
    def frame(g, t, dt):
        g.fade(0.88 ** (dt * REF_FPS))
        for i, phase in enumerate((0.0, math.pi)):
            cx = (COLS - 1) / 2 * (1 + math.sin(t * 1.7 + phase))
            cy = (ROWS - 1) / 2 * (1 + math.sin(t * 2.3 + phase * 0.5))
            color = ctx.palette(t * 0.1 + i * 0.5)
            for y in range(max(0, int(cy) - 2), min(ROWS, int(cy) + 3)):
                for x in range(max(0, int(cx) - 2), min(COLS, int(cx) + 3)):
                    k = math.exp(-((x - cx) ** 2 + (y - cy) ** 2) / 0.6)
                    g.add(x, y, scale(color, k))
    return frame
