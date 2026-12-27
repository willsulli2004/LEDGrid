"""Nature scenes."""

import math
import random

from ..color import gradient, hsv, mix, scale
from ..layout import COLS, ROWS
from ..noise import noise3
from . import REF_FPS, Ticker, glow, pattern


@pattern("aurora", "Northern lights: green and violet curtains")
def aurora(ctx):
    def frame(g, t, dt):
        for x in range(COLS):
            strength = min(1.0, 0.3 + 1.1 * noise3(x * 0.18, t * 0.25, 0))
            top = 1 + 3 * noise3(x * 0.25 + 10, t * 0.15, 5)    # where the curtain starts
            hue = 0.33 + 0.35 * noise3(x * 0.12, t * 0.1, 9)    # green -> blue -> violet
            for y in range(ROWS):
                d = y - top
                k = 0.0 if d < -1 else (d + 1 if d < 0 else math.exp(-d / 4.5))
                g.set(x, y, hsv(hue + y * 0.012, 0.9, k * strength))
    return frame


@pattern("ocean", "Rolling waves with foam on the crests")
def ocean(ctx):
    def frame(g, t, dt):
        for x in range(COLS):
            surface = 4.5 + 1.6 * math.sin(x * 0.5 + t * 1.4) + 1.0 * math.sin(x * 0.23 - t * 0.9)
            for y in range(ROWS):
                d = y - surface
                if d < -0.5:
                    c = (4, 6, 30)                               # night sky
                elif d < 0.5:
                    c = (200, 240, 255)                          # foam
                else:
                    depth = min(1.0, d / 6)
                    c = (0, 10 + 110 * (1 - depth), 255 * (1 - depth * 0.7))
                g.set(x, y, c)
    return frame


@pattern("rain", "Rain with lightning flashes")
def rain(ctx):
    def new_drop(anywhere=False):
        return {"x": random.randrange(COLS), "v": random.uniform(10, 16),
                "y": random.uniform(-ROWS, ROWS if anywhere else 0)}
    drops = [new_drop(True) for _ in range(10)]
    st = {"next": random.uniform(2, 5), "flashes": []}

    def frame(g, t, dt):
        g.fade(0.8 ** (dt * REF_FPS))
        for i, d in enumerate(drops):
            d["y"] += d["v"] * dt
            g.set(d["x"], int(d["y"]), (60, 110, 255))
            if d["y"] > ROWS:
                drops[i] = new_drop()
        if t >= st["next"]:                                      # a double flash
            st["flashes"] = [t, t + 0.12]
            st["next"] = t + random.uniform(3, 8)
        while st["flashes"] and st["flashes"][0] <= t:
            st["flashes"].pop(0)
            for y in range(ROWS):
                for x in range(COLS):
                    g.add(x, y, (170, 170, 200))
    return frame


@pattern("snow", "Snow falling and piling up, then melting")
def snow(ctx):
    pile = [0] * COLS
    flakes = []
    st = {"melting": False}
    spawn, melt = Ticker(0.3), Ticker(0.2)

    def land(x):
        for nx in (x - 1, x + 1):                                # roll off a steep pile
            if 0 <= nx < COLS and pile[nx] < pile[x] - 1:
                x = nx
                break
        pile[x] += 1
        if max(pile) >= 6:
            st["melting"] = True

    def frame(g, t, dt):
        if st["melting"]:
            for _ in range(melt.due(dt)):
                for x in range(COLS):
                    pile[x] = max(0, pile[x] - 1)
                if not any(pile):
                    st["melting"] = False
        else:
            for _ in range(spawn.due(dt)):
                flakes.append({"x": random.randrange(COLS), "y": -1.0,
                               "v": random.uniform(2.5, 4.5), "p": random.uniform(0, 6)})
        g.fill((0, 0, 14))
        for f in flakes[:]:
            f["y"] += f["v"] * dt
            x = min(COLS - 1, max(0, int(round(f["x"] + 0.8 * math.sin(t * 1.5 + f["p"])))))
            if f["y"] >= ROWS - 1 - pile[x]:
                flakes.remove(f)
                if not st["melting"]:
                    land(x)
            else:
                g.set(x, int(f["y"]), (230, 240, 255))
        for x in range(COLS):
            for h in range(pile[x]):
                g.set(x, ROWS - 1 - h, (200, 215, 255))
    return frame


_LAVA = [(0, 0, 0), (110, 0, 0), (255, 50, 0), (255, 170, 0), (255, 240, 120)]


@pattern("lava", "Lava lamp: slow glowing blobs that merge and split")
def lava(ctx):
    blobs = [(random.uniform(0.15, 0.4), random.uniform(0.2, 0.5), random.uniform(0, 6),
              random.uniform(0, 6), random.uniform(1.3, 2.2)) for _ in range(4)]

    def frame(g, t, dt):
        pos = [(7 + 6.5 * math.sin(t * a + p), 4.5 + 4.5 * math.sin(t * b + q), r * r)
               for a, b, p, q, r in blobs]
        for y in range(ROWS):
            for x in range(COLS):
                field = sum(rr / ((x - bx) ** 2 + (y - by) ** 2 + 0.3) for bx, by, rr in pos)
                g.set(x, y, gradient(_LAVA, (field - 0.5) / 1.6))
    return frame


_NIGHT = ((0, 0, 25), (10, 0, 40))          # sky at the top, at the horizon
_DAWN = ((60, 20, 110), (255, 110, 30))
_DAY = ((20, 90, 255), (150, 210, 255))


def _ease(k):
    k = min(1.0, max(0.0, k))
    return k * k * (3 - 2 * k)


@pattern("sunrise", "The sun rising over a changing sky, on a loop")
def sunrise(ctx):
    def frame(g, t, dt):
        p = (t % 40) / 40
        a, b = _ease(p / 0.4), _ease((p - 0.4) / 0.4)
        top = mix(mix(_NIGHT[0], _DAWN[0], a), _DAY[0], b)
        bottom = mix(mix(_NIGHT[1], _DAWN[1], a), _DAY[1], b)
        out = 1.0 if p < 0.9 else (1 - p) / 0.1                  # fade back to night
        sun_y = 11 - 8.5 * _ease(p / 0.8)
        for y in range(ROWS):
            sky = mix(top, bottom, y / (ROWS - 1))
            for x in range(COLS):
                d = math.hypot(x - 7, y - sun_y)
                k = 1.0 if d < 1.8 else math.exp(-(d - 1.8) * 1.2)
                g.set(x, y, scale(mix(sky, (255, 210, 70), k), out))
    return frame


@pattern("starfield", "Flying through stars at warp speed")
def starfield(ctx):
    def new_star():
        return {"a": random.uniform(0, 2 * math.pi), "r": random.uniform(0.1, 1.0),
                "tint": random.choice([(255, 255, 255), (190, 210, 255), (255, 235, 200)])}
    stars = [new_star() for _ in range(36)]
    for s in stars:
        s["r"] = random.uniform(0.2, 8)

    def frame(g, t, dt):
        g.fade(0.7 ** (dt * REF_FPS))
        for i, s in enumerate(stars):
            s["r"] += (s["r"] * 2.2 + 1.5) * dt
            x = 7 + math.cos(s["a"]) * s["r"]
            y = 4.5 + math.sin(s["a"]) * s["r"]
            if not (-1 < x < COLS and -1 < y < ROWS):
                stars[i] = new_star()
                continue
            g.set(int(round(x)), int(round(y)), scale(s["tint"], min(1.0, (s["r"] / 4.5) ** 1.5)))
    return frame


@pattern("fireflies", "Fireflies drifting and blinking in the dark")
def fireflies(ctx):
    flies = [(random.uniform(0, 100), random.uniform(1.5, 3.5), random.uniform(0, 6))
             for _ in range(9)]

    def frame(g, t, dt):
        g.fill((0, 3, 8))
        for seed, period, phase in flies:
            x = (COLS - 1) * noise3(seed, t * 0.12, 0)
            y = (ROWS - 1) * noise3(seed, t * 0.12, 7)
            k = max(0.0, math.sin(t * 2 * math.pi / period + phase)) ** 2
            glow(g, x, y, scale((200, 255, 40), 1.4 * k), 0.8)
    return frame
