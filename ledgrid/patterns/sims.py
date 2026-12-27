"""Small simulations."""

import math
import random
from collections import deque

from ..color import scale
from ..layout import COLS, ROWS
from . import REF_FPS, Ticker, glow, pattern


@pattern("balls", "Bouncing balls with gravity", uses_palette=True)
def balls(ctx):
    gravity = 30.0
    items = [{"x": random.uniform(1, COLS - 2), "y": random.uniform(0, 5),
              "vx": random.choice((-1, 1)) * random.uniform(2, 6), "vy": 0.0} for _ in range(5)]

    def frame(g, t, dt):
        g.fade(0.6 ** (dt * REF_FPS))
        for i, b in enumerate(items):
            b["vy"] += gravity * dt
            b["x"] += b["vx"] * dt
            b["y"] += b["vy"] * dt
            if b["x"] < 0:
                b["x"], b["vx"] = -b["x"], abs(b["vx"])
            elif b["x"] > COLS - 1:
                b["x"], b["vx"] = 2 * (COLS - 1) - b["x"], -abs(b["vx"])
            if b["y"] > ROWS - 1:
                b["y"] = ROWS - 1
                b["vy"] = -abs(b["vy"]) * 0.88
                if abs(b["vy"]) < 13:                            # running out: kick it again
                    b["vy"] = -random.uniform(16, 23)
            glow(g, b["x"], b["y"], ctx.palette(i / len(items)), 0.5)
    return frame


@pattern("fireworks", "Rockets that burst into falling sparks", uses_palette=True)
def fireworks(ctx):
    rockets, sparks = [], []
    st = {"next": 0.0}

    def frame(g, t, dt):
        g.fade(0.82 ** (dt * REF_FPS))
        if t >= st["next"]:
            rockets.append({"x": random.uniform(2, COLS - 3), "y": float(ROWS),
                            "vy": -random.uniform(9, 12), "top": random.uniform(1.5, 4.5),
                            "hue": random.random()})
            st["next"] = t + random.uniform(0.5, 1.4)
        for r in rockets[:]:
            r["y"] += r["vy"] * dt
            g.set(int(r["x"]), int(r["y"]), (255, 220, 160))
            if r["y"] <= r["top"]:
                rockets.remove(r)
                for i in range(16):
                    a = 2 * math.pi * i / 16 + random.uniform(-0.2, 0.2)
                    s = random.uniform(2.5, 6)
                    sparks.append({"x": r["x"], "y": r["y"], "vx": math.cos(a) * s,
                                   "vy": math.sin(a) * s, "age": 0.0,
                                   "life": random.uniform(0.7, 1.3),
                                   "hue": r["hue"] + random.uniform(-0.04, 0.04)})
        for s in sparks[:]:
            s["age"] += dt
            k = 1 - s["age"] / s["life"]
            if k <= 0:
                sparks.remove(s)
                continue
            s["vy"] += 5 * dt
            s["x"] += s["vx"] * dt
            s["y"] += s["vy"] * dt
            g.add(int(round(s["x"])), int(round(s["y"])), scale(ctx.palette(s["hue"]), k))
    return frame


@pattern("ant", "Langton's ant drawing its trail", uses_palette=True)
def ant(ctx):
    st = {}
    tick = Ticker(1 / 25)

    def reset():
        st.update(cells={}, x=COLS // 2, y=ROWS // 2, d=0, steps=0)
    reset()

    def step():
        pos = (st["x"], st["y"])
        if pos in st["cells"]:
            st["d"] = (st["d"] - 1) % 4
            del st["cells"][pos]
        else:
            st["d"] = (st["d"] + 1) % 4
            st["cells"][pos] = st["steps"]
        dx, dy = ((0, -1), (1, 0), (0, 1), (-1, 0))[st["d"]]
        st["x"], st["y"] = (st["x"] + dx) % COLS, (st["y"] + dy) % ROWS
        st["steps"] += 1
        if st["steps"] > 1500:
            reset()

    def frame(g, t, dt):
        for _ in range(tick.due(dt)):
            step()
        g.clear()
        for (x, y), born in st["cells"].items():
            g.set(x, y, ctx.palette(born * 0.004))
        g.set(st["x"], st["y"], (255, 255, 255))
    return frame


_MAZE_W, _MAZE_H = 7, 4          # cells; drawn on 15 x 9 pixels with walls between


def _build_maze():
    """Returns the pixels in the order they are carved, and the solution path."""
    def px(cell):
        return (1 + 2 * cell[0], 1 + 2 * cell[1])
    seen, stack, order = {(0, 0)}, [(0, 0)], [px((0, 0))]
    while stack:
        cx, cy = stack[-1]
        options = [(cx + dx, cy + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                   if 0 <= cx + dx < _MAZE_W and 0 <= cy + dy < _MAZE_H
                   and (cx + dx, cy + dy) not in seen]
        if not options:
            stack.pop()
            continue
        nxt = random.choice(options)
        seen.add(nxt)
        order.append((1 + cx + nxt[0], 1 + cy + nxt[1]))         # the wall between them
        order.append(px(nxt))
        stack.append(nxt)
    open_px = set(order)
    start, goal = px((0, 0)), px((_MAZE_W - 1, _MAZE_H - 1))
    prev, queue = {start: None}, deque([start])
    while queue:
        p = queue.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (p[0] + dx, p[1] + dy)
            if n in open_px and n not in prev:
                prev[n] = p
                queue.append(n)
    path, p = [], goal
    while p is not None:
        path.append(p)
        p = prev[p]
    return order, path[::-1]


@pattern("maze", "A maze is carved, then solved")
def maze(ctx):
    st = {}

    def reset():
        st["order"], st["path"] = _build_maze()
        st["t0"] = None
    reset()

    def frame(g, t, dt):
        if st["t0"] is None:
            st["t0"] = t
        age = t - st["t0"]
        order, path = st["order"], st["path"]
        carve_time, solve_time = len(order) / 20, len(path) / 14
        carved = min(len(order), int(age * 20) + 1)
        g.clear()
        open_px = set(order[:carved])
        for y in range(2 * _MAZE_H + 1):
            for x in range(COLS):
                if (x, y) not in open_px:
                    g.set(x, y, (0, 30, 150))
        if age < carve_time:
            g.set(*order[carved - 1], (255, 255, 255))
            return
        walked = min(len(path), int((age - carve_time) * 14) + 1)
        for p in path[:walked]:
            g.set(*p, (0, 255, 70))
        g.set(*path[0], (255, 40, 40))
        g.set(*path[-1], (255, 200, 0))
        if age > carve_time + solve_time + 2.5:
            reset()
    return frame


@pattern("sand", "Falling sand that piles up, then drains away", uses_palette=True)
def sand(ctx):
    cells = [[None] * COLS for _ in range(ROWS)]
    st = {"n": 0, "draining": False}
    tick = Ticker(1 / 25)

    def step():
        if st["draining"]:
            cells.pop()
            cells.insert(0, [None] * COLS)
            if not any(any(row) for row in cells):
                st["draining"] = False
            return
        for y in range(ROWS - 2, -1, -1):
            for x in (range(COLS) if st["n"] % 2 else range(COLS - 1, -1, -1)):
                c = cells[y][x]
                if c is None:
                    continue
                if cells[y + 1][x] is None:
                    cells[y + 1][x], cells[y][x] = c, None
                    continue
                for dx in random.sample((-1, 1), 2):
                    if 0 <= x + dx < COLS and cells[y + 1][x + dx] is None:
                        cells[y + 1][x + dx], cells[y][x] = c, None
                        break
        st["n"] += 1
        if st["n"] % 2 == 0:
            sx = int(7 + 6.9 * math.sin(st["n"] * 0.035))
            if cells[0][sx] is None:
                cells[0][sx] = ctx.palette(st["n"] * 0.004)
            else:
                st["draining"] = True                            # full to the top

    def frame(g, t, dt):
        for _ in range(tick.due(dt)):
            step()
        g.clear()
        for y in range(ROWS):
            for x in range(COLS):
                if cells[y][x] is not None:
                    g.set(x, y, cells[y][x])
    return frame
