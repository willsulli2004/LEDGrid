"""What the grid shows during a stretch and meditation session, one screen per phase.

    ready, position, stretch   the name passes by on top without a stop, the time below it, and
                               the two outer columns fill up with the share of the routine done
    ask                        a pulsing question mark
    settle, ending             a still, soft glow
    breathe                    a glow that grows and shrinks with the breath
    quiet                      only the minutes left
    end                        both streaks and the week, then the days of the month

A paused session shows the same screen, dimmed and pulsing slowly.

Low brightness swallows dim colours: at 20 of 255 the quiet red reaches the bulbs as 3,
and at half its strength as 0. So nothing is dimmed below the lowest level a bulb shows.
"""

import math

from .color import GAMMA_TABLE, clamp, contrast, scale
from .digits import clean_text, draw_char, draw_text, scroll_text, text_width
from .layout import COLS, ROWS
from .session import Session

DIM = 0.4                    # the time while getting into position, and the progress columns
GREY = (60, 60, 60)          # a weekday without a session, and the month's line
MAX_SHORT = 599              # M:SS has room for one digit of minutes
END_TURN = 5.0               # seconds of the streaks, before the month
BIG_STREAK = 100             # from here two streaks do not fit side by side
MAX_SHOWN = 999
CENTRE = ((COLS - 1) / 2, (ROWS - 1) / 2)
DISTANCE = [[math.hypot(x - CENTRE[0], y - CENTRE[1]) for x in range(COLS)] for y in range(ROWS)]
GLOW_SMALL, GLOW_BIG = 1.0, 8.5      # radius in bulbs, breathed out and breathed in
GLOW_EDGE = 2.5                      # bulbs over which it fades out
STILL_RADIUS, STILL_EDGE = 1.5, 7.0  # the still glow is all edge


class SessionScreen:
    def __init__(self, session: Session) -> None:
        self.session = session
        self._name: str | None = None
        self._name_t = 0.0

    def __call__(self, g, t: float, dt: float) -> None:
        s = self.session
        self._name_t += dt
        if s.name != self._name:             # a repeated message does not restart the name
            self._name, self._name_t = s.name, 0.0
            self._text = clean_text(s.name)
        # The lowest value of a channel that still lights a bulb at this brightness.
        level = s.brightness / 255 * g.max_brightness
        self._floor = next((v for v, k in enumerate(GAMMA_TABLE) if int(k * level) >= 1), 255)
        g.clear()
        getattr(self, f"_draw_{s.phase}")(g, t)
        if s.paused:
            self._pause(g, t)

    # ---- dimming ---------------------------------------------------------------
    def _least(self, color) -> float:
        """How far a colour can be dimmed before it goes black, as a factor up to 1."""
        top = max(color)
        return min(1.0, (self._floor + 0.5) / top) if top > 0 else 1.0

    def _dim(self, color, k: float):
        return scale(color, max(k, self._least(color)))

    def _pause(self, g, t: float) -> None:
        pulse = 0.5 + 0.5 * math.sin(t * 2)
        for y in range(ROWS):
            for x in range(COLS):
                c = g.buf[y][x]
                if clamp(max(c)) >= self._floor:       # what was dark stays dark
                    low = max(0.15, self._least(c))
                    high = max(low, 0.45, min(0.85, low * 1.5))
                    g.set(x, y, scale(c, low + (high - low) * pulse))

    # ---- stretching ------------------------------------------------------------
    def _draw_stretch(self, g, t: float, k: float = 1.0) -> None:
        s = self.session
        scroll_text(g, self._text, 0, s.color, self._name_t)
        color = self._dim(s.color, k)
        secs = math.ceil(s.seconds_left())
        if secs <= 99:
            text = str(secs)
            draw_text(g, text, (COLS - text_width(text)) // 2, 5, color)
        else:
            secs = min(secs, MAX_SHORT)
            for ch, x in zip(f"{secs // 60}{secs % 60:02d}", (1, 7, 11)):
                draw_text(g, ch, x, 5, color)
            g.set(5, 6, color)
            g.set(5, 8, color)
        # The other hue, since M:SS reaches right up to these columns.
        bar = self._dim(contrast(s.color), DIM)
        full = s.progress * 5
        for row in range(5):
            part = min(1.0, full - row)
            if part > 0:
                for x in (0, COLS - 1):
                    g.set(x, ROWS - 1 - row, scale(bar, part))

    _draw_ready = _draw_stretch

    def _draw_position(self, g, t: float) -> None:
        self._draw_stretch(g, t, DIM)

    def _draw_ask(self, g, t: float) -> None:
        color = self._dim(self.session.color, 0.65 + 0.35 * math.sin(t * 3))
        draw_char(g, "?", 4, 0, lambda x, y, t: color, t, size=2)

    # ---- meditation ------------------------------------------------------------
    def _glow(self, g, radius: float, edge: float) -> None:
        for y in range(ROWS):
            for x in range(COLS):
                k = (radius + edge - DISTANCE[y][x]) / edge
                if k > 0:
                    g.set(x, y, scale(self.session.color, min(1.0, k)))

    def _draw_settle(self, g, t: float) -> None:
        self._glow(g, STILL_RADIUS, STILL_EDGE)

    _draw_ending = _draw_settle

    def _draw_breathe(self, g, t: float) -> None:
        s = self.session
        at = s.elapsed() % (s.in_s + s.out_s)
        share = at / s.in_s if at < s.in_s else 1 - (at - s.in_s) / s.out_s
        share = 0.5 - 0.5 * math.cos(math.pi * share)        # slow at both ends, like a breath
        self._glow(g, GLOW_SMALL + (GLOW_BIG - GLOW_SMALL) * share, GLOW_EDGE)

    def _draw_quiet(self, g, t: float) -> None:
        minutes = min(MAX_SHOWN, math.ceil(self.session.seconds_left() / 60))
        text = str(minutes)
        draw_text(g, text, (COLS - text_width(text)) // 2, 2, self.session.color)

    # ---- the end ---------------------------------------------------------------
    def _numbers(self, g, key: str, y: int, colors) -> None:
        """Stretching in the left half, the meditation in the right half."""
        for part, color, x0 in zip(("stretch", "meditation"), colors, (0, 8)):
            text = str(min(99, self.session.stats[part][key]))
            draw_text(g, text, x0 + (7 - text_width(text)) // 2, y, color)

    def _draw_end(self, g, t: float) -> None:
        stats, at = self.session.stats, self.session.elapsed()
        colors = (self.session.color, self._dim(contrast(self.session.color), 1.0))
        grey = self._dim(GREY, 1.0)
        if at >= END_TURN:
            self._numbers(g, "month", 2, colors)
            for x in range(COLS):
                g.set(x, ROWS - 1, grey)
            return
        streaks = [stats["stretch"]["streak"], stats["meditation"]["streak"]]
        if max(streaks) < BIG_STREAK:
            self._numbers(g, "streak", 0, colors)
        else:                                          # one after the other
            i = 0 if at < END_TURN / 2 else 1
            text = str(min(MAX_SHOWN, streaks[i]))
            draw_text(g, text, (COLS - text_width(text)) // 2, 0, colors[i])
        for part, color, y in zip(("stretch", "meditation"), colors, (7, 9)):
            for day, done in enumerate(stats[part]["week"]):
                g.set(1 + 2 * day, y, color if done else grey)
