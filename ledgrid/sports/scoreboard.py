"""What the grid shows for a game. Scoreboard picks a scene and fades between them.

    board      the score (home team on the left), a dot per period, the clock
    goal       we scored: an explosion, GOAL, the scorer's number
    power      a power play: its time left under a draining bar in our colour
    kill       a penalty kill: the same over moving red stripes
    stats      a long stoppage: SHOTS, HITS... slide by, each with its numbers
    zamboni    an intermission: the board freezes over and a Zamboni clears it
    drop       the last two minutes before a puck drop
    fireworks  we won, taking turns with the board
    next       no game yet: both colours and when it starts

The scene "x" is drawn by _draw_x, with `t` the seconds since it began.
"""

import math
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from ..color import mix, scale
from ..digits import draw_char
from ..grid import Grid, NullOutput
from ..layout import COLS, ROWS
from ..patterns import Context, create
from . import Game, State

STALE = 120.0                      # seconds without data before the clock is hidden
LAST_MINUTES = 120.0               # the clock flashes at the end of a period
DROP_COUNTDOWN = 120.0             # seconds before a puck drop that the countdown starts
PENALTY_FLASH = 10.0               # the penalty clock flashes at the end
FADE = 0.8                         # seconds from one scene to the next
EXPLOSION = 5.0                    # seconds of GOAL
NUMBER = 4.0                       # seconds of the scorer's number
NUMBER_WAIT = 45.0                 # the league can name the scorer a little later
SCORE_FLASH = 5.0                  # a changed score flashes this long
WORD_SPEED = 9.0                   # columns a second
NUMBERS = 4.0                      # seconds that the numbers of one statistic stay
FREEZE = 60.0                      # seconds for the board to freeze over
ZAMBONI_SPEED = 7.0                # columns a second
BOARD_TURN = 12.0                  # the board's turn, between fireworks
FIREWORKS_TURN = 20.0

WHITE = (170, 170, 170)
DIM = (45, 45, 45)
BLUE = (40, 90, 200)               # the date of a game on another day
RED = (255, 30, 20)
ICE, SCRATCH = (45, 95, 170), (95, 150, 215)

STATS = (("SHOTS", "shots"), ("HITS", "hits"), ("BLOCKS", "blocks"), ("FACEOFFS", "faceoffs"))


def _text(g, text: str, x: int, y: int, color, size: int = 1) -> None:
    for i, ch in enumerate(text):
        draw_char(g, ch, x + i * (3 * size + 1), y, lambda px, py, t: color, 0.0, size=size)


def _width(text: str) -> int:
    return len(text) * 4 - 1


def _pair(g, left: str, right: str, color, colon: bool = True) -> None:
    """LL:RR across the bottom half."""
    for ch, x in zip(left + right, (0, 4, 8, 12)):
        _text(g, ch, x, 5, color)
    if colon:
        g.set(7, 6, color)
        g.set(7, 8, color)


def _ends(g, left: int, right: int, y: int, left_color, right_color) -> None:
    """Two numbers at the two ends of a row."""
    a, b = str(min(left, 99)), str(min(right, 99))
    _text(g, a, 0, y, left_color)
    _text(g, b, COLS - _width(b), y, right_color)


class Scoreboard:
    def __init__(self, game_fn: Callable[[], Game | None], wall: Callable[[], float],
                 tz: ZoneInfo, use_24h: Callable[[], bool],
                 drop_delay: Callable[[], float] = lambda: 0.0) -> None:
        self._game_fn, self._wall, self._tz = game_fn, wall, tz
        self._use_24h, self._drop_delay = use_24h, drop_delay
        self._stage = Grid(NullOutput())            # scenes draw here, then it is faded in
        self._before: list[list] | None = None      # the last picture of the scene before
        self.scene = ""
        self._scene_t = 0.0
        self._seen: Game | None = None
        self._goal_t: float | None = None           # seconds since we scored
        self._number_t: float | None = None         # seconds since the scorer was shown
        self._their_goal_t: float | None = None
        self._turning = False                       # two scenes are taking turns
        self._turn_t = 0.0
        self._penalty_full = 120.0                  # what a full penalty bar stands for
        self._stat = 0                              # goes on where the last stoppage ended
        self._stat_t = 0.0
        colors = Context()
        colors.palette = self._firework_color
        self._fireworks = create("fireworks", colors)

    def __call__(self, g: Grid, t: float, dt: float) -> None:
        game, now = self._game_fn(), self._wall()
        self._notice(game, dt)
        scene = self._pick(game, now, dt)
        if scene != self.scene:
            self._before = [row[:] for row in self._stage.buf] if self.scene else None
            self.scene, self._scene_t = scene, 0.0
            self._penalty_full, self._stat_t = 120.0, 0.0
            self._stage.clear()
        self._scene_t += dt
        if scene != "fireworks":                    # that one fades its own trails
            self._stage.clear()
        getattr(self, f"_draw_{scene}")(self._stage, game, now, self._scene_t, dt)

        cut = self._before is None or scene == "goal"
        k = 1.0 if cut else min(1.0, self._scene_t / FADE)
        for y in range(ROWS):
            for x in range(COLS):
                new = self._stage.buf[y][x]
                g.set(x, y, new if k >= 1 else mix(self._before[y][x], new, k))

    # ---- what to show --------------------------------------------------------
    def _notice(self, game: Game | None, dt: float) -> None:
        """Goals since the last frame, and how long ago they were."""
        old, self._seen = self._seen, game
        if self._goal_t is not None:
            self._goal_t += dt
            if self._number_t is not None:
                self._number_t += dt
            elif game and game.scorer is not None and EXPLOSION <= self._goal_t < NUMBER_WAIT:
                self._number_t = 0.0
        if self._their_goal_t is not None:
            self._their_goal_t += dt
        if game is None or old is None or old.id != game.id \
                or old.us.abbrev != game.us.abbrev or old.state is not State.LIVE:
            return
        if game.us.score > old.us.score:
            self._goal_t, self._number_t = 0.0, None
        if game.them.score > old.them.score:
            self._their_goal_t = 0.0

    def _turns(self, scene: str, seconds: float) -> str:
        """Takes turns between `scene` and the board."""
        self._turning = True
        return scene if self._turn_t % (seconds + BOARD_TURN) < seconds else "board"

    def _pick(self, game: Game | None, now: float, dt: float) -> str:
        self._turn_t = self._turn_t + dt if self._turning else 0.0
        self._turning = False
        if game is None:
            return "nothing"
        if self._goal_t is not None:
            if self._goal_t < EXPLOSION or (self._number_t is not None and self._number_t < NUMBER):
                return "goal"
            if self._goal_t < EXPLOSION + NUMBER + SCORE_FLASH:
                return "board"                      # with our new score flashing
        if game.state is State.NEXT:
            return "drop" if self._until_drop(game, now) <= DROP_COUNTDOWN else "next"
        if game.state is State.FINAL:
            won = game.us.score > game.them.score
            return self._turns("fireworks", FIREWORKS_TURN) if won else "board"
        if now - game.at > STALE:
            return "board"
        if game.intermission:
            if game.period >= 3 and game.us.score != game.them.score:
                return "board"                      # it is over, the league just has not said so
            if game.clock_left(now) <= DROP_COUNTDOWN:
                return "drop"
            return "zamboni"
        if game.power_play_seconds(now) > 0:
            return "power" if game.power_play == "us" else "kill"
        return "stats" if game.long_stop else "board"

    def _until_drop(self, game: Game, now: float) -> float:
        if game.state is State.NEXT:
            return game.start + self._drop_delay() - now
        return game.clock_left(now)

    # ---- the scenes ----------------------------------------------------------
    def _draw_nothing(self, g, game, now, t, dt) -> None:
        _text(g, "--", 4, 2, (60, 60, 60))

    def _draw_next(self, g, game, now, t, dt) -> None:
        for y in range(1, 4):
            for x in range(6):
                g.set(x, y, game.left.color)
                g.set(COLS - 1 - x, y, game.right.color)
        start = datetime.fromtimestamp(game.start, self._tz)
        if start.date() == datetime.fromtimestamp(now, self._tz).date():
            hour = start.hour if self._use_24h() else start.hour % 12 or 12
            _pair(g, f"{hour:2d}", f"{start.minute:02d}", WHITE)
        else:                                       # another day: month and day
            _pair(g, f"{start.month:2d}", f"{start.day:2d}", BLUE, colon=False)

    def _draw_board(self, g, game, now, t, dt) -> None:
        def color(side, since, until):
            off = since is not None and since < until and int(since * 4) % 2
            return scale(side.color, 0.1) if off else side.color

        ours = color(game.us, self._goal_t, EXPLOSION + NUMBER + SCORE_FLASH)
        theirs = color(game.them, self._their_goal_t, SCORE_FLASH)
        left, right = game.left, game.right
        _ends(g, left.score, right.score, 0, *((ours, theirs) if game.home else (theirs, ours)))

        if game.state is State.FINAL:
            winner = game.us if game.us.score > game.them.score else game.them
            for x in range(COLS):
                for y in (7, 8):
                    g.set(x, y, scale(winner.color, 0.5 + 0.2 * math.sin(t * 2 - x * 0.5)))
            return
        if max(left.score, right.score) < 10:       # two digits need the middle
            self._periods(g, game, t)
        if now - game.at > STALE:
            _pair(g, "--", "--", (60, 60, 60))
        elif game.period_type != "SO":
            secs = math.ceil(game.clock_left(now))
            clock = WHITE
            if not game.intermission and secs <= LAST_MINUTES and int(t * 2) % 2:
                clock = scale(clock, 0.15)
            _pair(g, f"{min(secs // 60, 99):2d}", f"{secs % 60:02d}", clock)

    def _periods(self, g, game, t) -> None:
        for i, x in enumerate((5, 7, 9)):
            current = i + 1 == game.period and not game.intermission
            if current or game.period_type != "REG":
                g.set(x, 2, scale((255, 255, 255), 0.5 + 0.4 * math.sin(t * 4)))
            else:
                g.set(x, 2, (200, 200, 200) if i + 1 <= game.period else DIM)

    def _draw_goal(self, g, game, now, t, dt) -> None:
        since = self._goal_t
        number = since >= EXPLOSION
        strength = 0.3 if number else 1.0
        for y in range(ROWS):                       # rings racing out from the middle
            for x in range(COLS):
                r = math.hypot(x - 7, y - 4.5)
                if r < since * 14:
                    v = 0.5 + 0.5 * math.sin(r * 1.3 - since * 10)
                    g.set(x, y, scale(game.us.color, strength * v * v))
        if since < 0.5 or int(since * 3) % 3 == 2:  # first the blast, then flashing text
            return
        if number:
            text = str(game.scorer if game.scorer is not None else game.us.score)
            _text(g, text, (COLS - (len(text) * 7 - 1)) // 2, 0, (255, 255, 255), size=2)
        else:
            for y in range(1, 8):                   # a dark band, so the word stands out
                for x in range(COLS):
                    g.set(x, y, scale(g.buf[y][x], 0.08))
            _text(g, "GOAL", 0, 2, (255, 255, 255))

    def _penalty_clock(self, g, game, now, y, color, t) -> float:
        """Draws M:SS in the middle. Returns how much of the penalty is left, 0 to 1."""
        left = game.power_play_seconds(now)
        self._penalty_full = max(self._penalty_full, left)      # a double minor is longer
        secs = math.ceil(left)
        if left <= PENALTY_FLASH and int(t * 4) % 2:
            color = scale(color, 0.12)
        _text(g, str(min(secs // 60, 9)), 1, y, color)
        g.set(5, y + 1, color)
        g.set(5, y + 3, color)
        _text(g, f"{secs % 60:02d}", 7, y, color)
        return left / self._penalty_full

    def _draw_power(self, g, game, now, t, dt) -> None:
        part = self._penalty_clock(g, game, now, 4, game.us.color, t)
        for x in range(COLS):
            lit = x < math.ceil(part * COLS)
            for y in (0, 1):
                g.set(x, y, scale(game.us.color, 0.75 + 0.25 * math.sin(t * 5 - x * 0.7))
                      if lit else (18, 18, 18))

    def _draw_kill(self, g, game, now, t, dt) -> None:
        part = self._penalty_clock(g, game, now, 1, RED, t)
        for x in range(COLS):
            lit = x < math.ceil(part * COLS)
            for y in (7, 8, 9):
                stripe = (x + y + int(t * 5)) % 4 < 2
                g.set(x, y, (RED if stripe else WHITE) if lit else (18, 18, 18))

    def _draw_stats(self, g, game, now, t, dt) -> None:
        self._stat_t += dt
        word, name = STATS[self._stat % len(STATS)]
        sliding = (COLS + _width(word)) / WORD_SPEED
        if self._stat_t >= sliding + NUMBERS:
            self._stat, self._stat_t = self._stat + 1, 0.0
            return
        if self._stat_t < sliding:
            _text(g, word, math.floor(COLS - self._stat_t * WORD_SPEED), 2, WHITE)
            return
        left, right = game.left, game.right
        a, b = getattr(left, name), getattr(right, name)
        _ends(g, a, b, 1, left.color, right.color)
        share = a / (a + b) if a + b else 0.5
        share = 0.5 + (share - 0.5) * min(1.0, (self._stat_t - sliding) / 0.6)
        split = min(COLS - 1, max(1, round(share * COLS)))
        for x in range(COLS):
            for y in (7, 8, 9):
                g.set(x, y, scale(left.color if x < split else right.color,
                                  0.9 if y == 8 else 0.45))

    def _draw_zamboni(self, g, game, now, t, dt) -> None:
        """The board freezes over; a first pass thaws it halfway, a second one fully."""
        self._draw_board(g, game, now, t, dt)
        lanes = ROWS // 2                           # two rows each
        t %= FREEZE + 2 * lanes * (COLS + 4) / ZAMBONI_SPEED
        frozen = min(1.0, t / FREEZE)
        step, along = divmod(max(0.0, t - FREEZE) * ZAMBONI_SPEED, COLS + 4)
        back = math.floor(along) - 4                # its rear end, counted along the lane
        for y in range(ROWS):
            down, up = y // 2, 2 * lanes - 1 - y // 2     # the steps that drive over this row
            for x in range(COLS):
                ice = frozen
                for lane, thawed in ((down, 0.5), (up, 0.0)):
                    pos = x if lane % 2 == 0 else COLS - 1 - x
                    if step > lane or (step == lane and pos < back):
                        ice = thawed
                g.set(x, y, mix(g.buf[y][x], SCRATCH if (x * 7 + y * 5) % 4 == 0 else ICE, ice))
                pos = x if step % 2 == 0 else COLS - 1 - x
                if t > FREEZE and step in (down, up) and back <= pos < back + 4:
                    g.set(x, y, (230, 230, 230) if pos == back + 3 else RED)

    def _draw_drop(self, g, game, now, t, dt) -> None:
        secs = math.ceil(max(0.0, self._until_drop(game, now)))
        for y in range(ROWS):
            g.set(0, y, game.left.color)
            g.set(COLS - 1, y, game.right.color)
            if secs <= 99:                          # three digits need the room
                g.set(1, y, scale(game.left.color, 0.3))
                g.set(COLS - 2, y, scale(game.right.color, 0.3))
        if secs:                                    # at 0 only the puck is left, waiting
            text = str(secs)
            on = secs > 10 or int(t * 4) % 2 == 0
            _text(g, text, (COLS - _width(text)) // 2, 1, WHITE if on else scale(WHITE, 0.15))
        puck = 7 + 4 * math.sin(t * 2)
        for x in range(2, COLS - 2):
            g.set(x, 8, scale((255, 255, 255), max(0.0, 1 - abs(x - puck) * 0.7)))

    def _draw_fireworks(self, g, game, now, t, dt) -> None:
        self._fireworks(g, t * 1.5, dt * 1.5)      # a livelier show than the pattern

    def _firework_color(self, pos: float):
        """Our colour, with a white one now and then."""
        return (255, 255, 255) if pos % 1 > 0.7 or self._seen is None else self._seen.us.color
