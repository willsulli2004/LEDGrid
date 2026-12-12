"""Games that play themselves."""

import random
from collections import deque

from ..color import hsv, scale
from ..layout import COLS, ROWS
from . import REF_FPS, Ticker, pattern

_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def _neighbours(p):
    for dx, dy in _DIRS:
        x, y = p[0] + dx, p[1] + dy
        if 0 <= x < COLS and 0 <= y < ROWS:
            yield (x, y)


# ---- snake -----------------------------------------------------------------
@pattern("snake", "Snake that plays itself")
def snake(ctx):
    st = {}
    tick = Ticker(1 / 12)

    def place_food():
        free = [(x, y) for x in range(COLS) for y in range(ROWS) if (x, y) not in st["body"]]
        st["food"] = random.choice(free) if free else None

    def reset():
        st["body"] = [(4, 5), (3, 5), (2, 5)]                    # head first
        st["dead"] = 0.0
        place_food()
    reset()

    def room(start, blocked):
        seen, queue = {start}, deque([start])
        while queue:
            for n in _neighbours(queue.popleft()):
                if n not in seen and n not in blocked:
                    seen.add(n)
                    queue.append(n)
        return len(seen)

    def next_cell():
        head, food = st["body"][0], st["food"]
        blocked = set(st["body"][:-1])                           # the tail moves out of the way
        prev, queue = {head: None}, deque([head])
        while queue and food not in prev:
            p = queue.popleft()
            for n in _neighbours(p):
                if n not in prev and n not in blocked:
                    prev[n] = p
                    queue.append(n)
        if food in prev:                                         # shortest way to the food
            p = food
            while prev[p] != head:
                p = prev[p]
            return p
        options = [n for n in _neighbours(head) if n not in blocked]
        return max(options, key=lambda n: room(n, blocked)) if options else None

    def step():
        nxt = next_cell()
        if nxt is None:
            st["dead"] = 1.0
            return
        st["body"].insert(0, nxt)
        if nxt == st["food"]:
            place_food()
            if st["food"] is None or len(st["body"]) > 70:
                st["dead"] = 1.0
        else:
            st["body"].pop()

    def frame(g, t, dt):
        g.clear()
        if st["dead"] > 0:                                       # flash red, then start over
            st["dead"] -= dt
            k = 0.3 + 0.7 * (int(st["dead"] * 8) % 2)
            for x, y in st["body"]:
                g.set(x, y, (255 * k, 0, 0))
            if st["dead"] <= 0:
                reset()
            return
        for _ in range(tick.due(dt)):
            if st["dead"] <= 0:
                step()
        n = len(st["body"])
        for i, (x, y) in enumerate(st["body"]):
            g.set(x, y, (0, 230 - 150 * i / n, 60))
        g.set(*st["body"][0], (200, 255, 200))
        if st["food"]:
            g.set(*st["food"], (255, 30, 30))
    return frame


# ---- pong ------------------------------------------------------------------
@pattern("pong", "Pong, computer against computer")
def pong(ctx):
    st = {"paddle": [4.5, 4.5], "flash": 0.0, "winner": 0}

    def serve(direction):
        st.update(x=7.0, y=4.5, vx=direction * 9.0, vy=random.uniform(-4, 4),
                  aim=[random.uniform(-1.7, 1.7), random.uniform(-1.7, 1.7)])
    serve(random.choice((-1, 1)))

    def hit(side, edge):
        """The ball reached a paddle's column: bounce it or score."""
        off = st["y"] - st["paddle"][side]
        if abs(off) <= 1.6:
            st["x"] = 2 * edge - st["x"]
            st["vx"] = max(-16.0, min(16.0, -st["vx"] * 1.04))
            st["vy"] = max(-10.0, min(10.0, st["vy"] + off * 2.5))
            st["aim"][side] = random.uniform(-1.9, 1.9)          # sometimes it will miss
        else:
            st["winner"], st["flash"] = 1 - side, 0.8

    def frame(g, t, dt):
        g.clear()
        if st["flash"] > 0:
            st["flash"] -= dt
            k = 0.2 + 0.5 * (int(st["flash"] * 10) % 2)
            for y in range(ROWS):
                for x in (range(7) if st["winner"] == 0 else range(8, COLS)):
                    g.set(x, y, (0, 160 * k, 255 * k))
            if st["flash"] <= 0:
                serve(1 if st["winner"] == 0 else -1)
        else:
            st["x"] += st["vx"] * dt
            st["y"] += st["vy"] * dt
            if st["y"] < 0:
                st["y"], st["vy"] = -st["y"], abs(st["vy"])
            elif st["y"] > ROWS - 1:
                st["y"], st["vy"] = 2 * (ROWS - 1) - st["y"], -abs(st["vy"])
            for side, coming in ((0, st["vx"] < 0), (1, st["vx"] > 0)):
                target = st["y"] + st["aim"][side] if coming else 4.5
                move = max(-8 * dt, min(8 * dt, target - st["paddle"][side]))
                st["paddle"][side] = max(1.0, min(ROWS - 2.0, st["paddle"][side] + move))
            if st["x"] <= 1 and st["vx"] < 0:
                hit(0, 1)
            elif st["x"] >= COLS - 2 and st["vx"] > 0:
                hit(1, COLS - 2)
        for y in range(0, ROWS, 2):
            g.set(7, y, (25, 25, 25))                            # the net
        for side, x in ((0, 0), (1, COLS - 1)):
            centre = int(round(st["paddle"][side]))
            for y in (centre - 1, centre, centre + 1):
                g.set(x, y, (60, 150, 255))
        g.set(int(round(st["x"])), int(round(st["y"])), (255, 255, 255))
    return frame


# ---- breakout --------------------------------------------------------------
@pattern("breakout", "Breakout: the paddle clears the bricks by itself")
def breakout(ctx):
    st = {"paddle": 7.0}

    def launch():
        st.update(x=st["paddle"], y=7.5, vx=random.uniform(-5, 5), vy=-9.0)

    def new_level():
        st["bricks"] = {(x, y) for x in range(COLS) for y in (1, 2, 3)}
        st["idle"] = 0.0
        launch()
    new_level()

    def move(h):
        x, y = st["x"] + st["vx"] * h, st["y"] + st["vy"] * h
        if x < 0:
            x, st["vx"] = -x, abs(st["vx"])
        elif x > COLS - 1:
            x, st["vx"] = 2 * (COLS - 1) - x, -abs(st["vx"])
        if y < 0:
            y, st["vy"] = -y, abs(st["vy"])
        cell = (int(round(x)), int(round(y)))
        if cell in st["bricks"]:
            st["bricks"].discard(cell)
            st["vy"] = -st["vy"]
            st["idle"] = 0.0
            y = st["y"]
        if st["vy"] > 0 and y >= 8.3:
            off = x - st["paddle"]
            if abs(off) <= 2.2 and y < 9.5:
                st["vy"] = -abs(st["vy"])
                st["vx"] = max(-9.0, min(9.0, off * 3.5 + random.uniform(-1.5, 1.5)))
                y = 8.3
            elif y > ROWS + 0.5:
                launch()
                return
        st["x"], st["y"] = x, y

    def frame(g, t, dt):
        for _ in range(2):
            move(dt / 2)
        reach = max(-14 * dt, min(14 * dt, st["x"] - st["paddle"]))
        st["paddle"] = max(1.5, min(COLS - 2.5, st["paddle"] + reach))
        st["idle"] += dt
        if not st["bricks"] or st["idle"] > 25:
            new_level()
        g.clear()
        for x, y in st["bricks"]:
            g.set(x, y, hsv((y - 1) * 0.07))                     # red, orange, yellow rows
        left = int(round(st["paddle"] - 1.5))
        for x in range(left, left + 4):
            g.set(x, ROWS - 1, (60, 150, 255))
        g.set(int(round(st["x"])), int(round(st["y"])), (255, 255, 255))
    return frame


# ---- tetris ----------------------------------------------------------------
def _rotations(cells):
    out, cur = [], cells
    for _ in range(4):
        mx, my = min(x for x, _ in cur), min(y for _, y in cur)
        norm = tuple(sorted((x - mx, y - my) for x, y in cur))
        if norm not in out:
            out.append(norm)
        cur = [(-y, x) for x, y in cur]
    return out


_PIECES = [(hue, _rotations(cells)) for hue, cells in (
    (0.50, [(0, 0), (1, 0), (2, 0), (3, 0)]),    # I
    (0.15, [(0, 0), (1, 0), (0, 1), (1, 1)]),    # O
    (0.80, [(0, 0), (1, 0), (2, 0), (1, 1)]),    # T
    (0.08, [(0, 0), (1, 0), (2, 0), (0, 1)]),    # L
    (0.65, [(0, 0), (1, 0), (2, 0), (2, 1)]),    # J
    (0.33, [(1, 0), (2, 0), (0, 1), (1, 1)]),    # S
    (0.00, [(0, 0), (1, 0), (1, 1), (2, 1)]),    # Z
)]


@pattern("tetris", "Falling blocks, stacked by the computer")
def tetris(ctx):
    st = {}
    tick = Ticker(1 / 14)

    def fits(cells, px, py):
        return all(0 <= px + x < COLS and py + y < ROWS and st["board"][py + y][px + x] is None
                   for x, y in cells)

    def score(cells, px, py):
        """How good the board looks after dropping the piece here."""
        filled = [[c is not None for c in row] for row in st["board"]]
        for x, y in cells:
            filled[py + y][px + x] = True
        lines = sum(all(row) for row in filled)
        rows = [[False] * COLS] * lines + [row for row in filled if not all(row)]
        heights, holes = [], 0
        for x in range(COLS):
            height = 0
            for y in range(ROWS):
                if rows[y][x]:
                    height = height or ROWS - y
                elif height:
                    holes += 1
            heights.append(height)
        bumps = sum(abs(heights[i] - heights[i + 1]) for i in range(COLS - 1))
        return lines * 8 - sum(heights) * 0.5 - holes * 4 - bumps * 0.4 - max(heights) * 0.5

    def spawn():
        hue, rotations = random.choice(_PIECES)
        best = None
        for cells in rotations:
            width = max(x for x, _ in cells) + 1
            for px in range(COLS - width + 1):
                if not fits(cells, px, 0):
                    continue
                py = 0
                while fits(cells, px, py + 1):
                    py += 1
                value = score(cells, px, py)
                if best is None or value > best[0]:
                    best = (value, cells, px)
        if best is None:
            st["over"] = 1.5
            st["piece"] = None
            return
        cells = best[1]
        start = min(6, COLS - (max(x for x, _ in cells) + 1))
        if not fits(cells, start, 0):
            start = best[2]
        st["piece"] = {"cells": cells, "x": start, "y": 0, "target": best[2], "color": hsv(hue)}

    def reset():
        st.update(board=[[None] * COLS for _ in range(ROWS)], clearing=[], wait=0, over=0.0)
        spawn()
    reset()

    def step():
        board = st["board"]
        if st["clearing"]:
            st["wait"] -= 1
            if st["wait"] <= 0:
                kept = [row for y, row in enumerate(board) if y not in st["clearing"]]
                st["board"] = [[None] * COLS for _ in st["clearing"]] + kept
                st["clearing"] = []
                spawn()
            return
        p = st["piece"]
        if p["y"] == 0 and p["x"] != p["target"]:                # slide along the top first
            nx = p["x"] + (1 if p["target"] > p["x"] else -1)
            if fits(p["cells"], nx, 0):
                p["x"] = nx
                return
        if fits(p["cells"], p["x"], p["y"] + 1):
            p["y"] += 1
            return
        for x, y in p["cells"]:                                  # landed
            board[p["y"] + y][p["x"] + x] = p["color"]
        st["piece"] = None
        st["clearing"] = [y for y in range(ROWS) if all(c is not None for c in board[y])]
        if st["clearing"]:
            st["wait"] = 4
        else:
            spawn()

    def frame(g, t, dt):
        if st["over"] > 0:                                       # stacked out: fade and restart
            st["over"] -= dt
            g.fade(0.9 ** (dt * REF_FPS))
            if st["over"] <= 0:
                reset()
            return
        for _ in range(tick.due(dt)):
            if st["over"] <= 0:
                step()
        g.clear()
        for y in range(ROWS):
            for x in range(COLS):
                if st["board"][y][x] is not None:
                    g.set(x, y, (255, 255, 255) if y in st["clearing"]
                          else scale(st["board"][y][x], 0.75))
        p = st["piece"]
        if p:
            for x, y in p["cells"]:
                g.set(p["x"] + x, p["y"] + y, p["color"])
    return frame
