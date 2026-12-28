"""Numbers, clocks and text, from the original digits.py.

Every mode is a factory that returns frame(grid, t, dt), like the patterns.
The clocks take `now_fn`, which returns the current local time, so tests can
supply a fake clock.
"""

import colorsys
import math
import unicodedata
from datetime import datetime
from typing import Callable

from .color import hsv, scale
from .layout import COLS, ROWS

# 3x5 font. Doubled to 6x10 it fills the whole panel height for 2-digit numbers.
# M, N, Q and W are wider and the apostrophe is narrower: use text_width and draw_text
# for words that may hold them.
FONT = {
    "0": ["111", "101", "101", "101", "111"],
    "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"],
    "3": ["111", "001", "111", "001", "111"],
    "4": ["101", "101", "111", "001", "001"],
    "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"],
    "7": ["111", "001", "001", "001", "001"],
    "8": ["111", "101", "111", "101", "111"],
    "9": ["111", "101", "111", "001", "111"],
    "-": ["000", "000", "111", "000", "000"],
    " ": ["000", "000", "000", "000", "000"],
    "A": ["111", "101", "111", "101", "101"],
    "B": ["110", "101", "110", "101", "110"],
    "C": ["111", "100", "100", "100", "111"],
    "E": ["111", "100", "110", "100", "111"],
    "F": ["111", "100", "110", "100", "100"],
    "G": ["111", "100", "101", "101", "111"],
    "H": ["101", "101", "111", "101", "101"],
    "I": ["111", "010", "010", "010", "111"],
    "K": ["101", "101", "110", "101", "101"],
    "L": ["100", "100", "100", "100", "111"],
    "O": ["111", "101", "101", "101", "111"],
    "S": ["111", "100", "111", "001", "111"],
    "T": ["111", "010", "010", "010", "010"],
    "D": ["110", "101", "101", "101", "110"],
    "J": ["001", "001", "001", "101", "111"],
    "M": ["10001", "11011", "10101", "10001", "10001"],
    "N": ["1001", "1101", "1011", "1001", "1001"],
    "P": ["111", "101", "111", "100", "100"],
    "Q": ["1110", "1010", "1010", "1010", "1111"],
    "R": ["110", "101", "110", "101", "101"],
    "U": ["101", "101", "101", "101", "111"],
    "V": ["101", "101", "101", "101", "010"],
    "W": ["10001", "10001", "10101", "11011", "10001"],
    "X": ["101", "101", "010", "101", "101"],
    "Y": ["101", "101", "010", "010", "010"],
    "Z": ["111", "001", "010", "100", "111"],
    "'": ["1", "1", "0", "0", "0"],
    "?": ["111", "001", "011", "000", "010"],
}

NUMBER_MIN, NUMBER_MAX = -999, 9999  # what fits: at most 4 characters

SCROLL_SPEED = 8.0                   # columns a second
SCROLL_WAIT = 1.0                    # seconds at the start of each round
SCROLL_GAP = 9                       # dark columns between two rounds


# ---- color -----------------------------------------------------------------
def make_color(spec, hue_shift: float = 0.0):
    """Returns color_fn(x, y, t) -> (r, g, b). spec is "rainbow" or an (r, g, b)."""
    if spec == "rainbow":
        return lambda x, y, t: hsv((x + y) / 30 + t * 0.1 + hue_shift)
    h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in spec))
    c = hsv(h + hue_shift, s, v)
    if hue_shift and s < 0.1:            # white has no hue to shift, so dim it instead
        c = scale(c, 0.5)
    return lambda x, y, t: c


# ---- drawing ---------------------------------------------------------------
def draw_char(g, ch, x0, y0, color_fn, t, size=1):
    for r, bits in enumerate(FONT[ch]):
        for c, bit in enumerate(bits):
            if bit == "1":
                for dy in range(size):
                    for dx in range(size):
                        x, y = x0 + c * size + dx, y0 + r * size + dy
                        g.set(x, y, color_fn(x, y, t))


def clean_text(text: str) -> str:
    """The text in letters the font has. Phones type a curly apostrophe; accents are dropped."""
    text = unicodedata.normalize("NFKD", text.replace("\u2019", "'").replace("\u2018", "'"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).upper()
    return " ".join("".join(ch if ch in FONT else " " for ch in text).split())


def text_width(text: str) -> int:
    return sum(len(FONT[ch][0]) + 1 for ch in text) - 1


def draw_text(g, text: str, x: int, y: int, color) -> None:
    """Text in one colour from column x, which may lie off the grid."""
    for ch in text:
        width = len(FONT[ch][0])
        if -width < x < COLS:
            draw_char(g, ch, x, y, lambda px, py, t: color, 0.0)
        x += width + 1


def scroll_text(g, text: str, y: int, color, t: float) -> None:
    """One line of text: centred if it fits, or sliding by, over and over."""
    width = text_width(text)
    if width <= COLS:
        draw_text(g, text, (COLS - width) // 2, y, color)
        return
    # It waits a moment with its start in view, then the next round follows behind it.
    travel = width + SCROLL_GAP
    offset = int(max(0.0, t % (SCROLL_WAIT + travel / SCROLL_SPEED) - SCROLL_WAIT) * SCROLL_SPEED)
    draw_text(g, text, -offset, y, color)
    draw_text(g, text, travel - offset, y, color)


def fits(n) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and NUMBER_MIN <= n <= NUMBER_MAX


def draw_error(g, t):
    """A red X that pulses: the value cannot be shown."""
    c = scale((255, 0, 0), 0.6 + 0.4 * (int(t * 2) % 2))
    for i in range(ROWS):
        for x in (3 + i, 11 - i):
            g.set(x, i, c)
            g.set(x + 1, i, c)


def draw_number(g, n, color_fn, t):
    if not fits(n):
        draw_error(g, t)
        return
    s = str(n)
    if len(s) == 1:                      # one big 6x10 digit, centered
        draw_char(g, s, 4, 0, color_fn, t, size=2)
    elif len(s) == 2:                    # two big characters: 1 | 6 | 1 | 6 | 1
        draw_char(g, s[0], 1, 0, color_fn, t, size=2)
        draw_char(g, s[1], 8, 0, color_fn, t, size=2)
    else:                                # small 3x5 characters, centered
        width = len(s) * 4 - 1
        x0 = (COLS - width) // 2
        for i, ch in enumerate(s):
            draw_char(g, ch, x0 + i * 4, 2, color_fn, t)


def seconds_bar(g, sec, color):
    """Bottom row fills left->right over the minute (1 column = 4 seconds)."""
    for x in range(sec * COLS // 60 + 1):
        g.set(x, ROWS - 1, color)


# ---- modes -----------------------------------------------------------------
def clock(color_fn, minute_color_fn, now_fn: Callable[[], datetime], use_24h=False):
    def frame(g, t, dt):
        now = now_fn()
        hour = now.hour if use_24h else (now.hour % 12 or 12)
        hh = f"{hour:02d}" if use_24h else f"{hour:2d}"
        mm = f"{now.minute:02d}"
        g.clear()
        y0 = 2                           # digits on rows 2-6
        for ch, x in zip(hh, (0, 4)):      # H H : M M
            draw_char(g, ch, x, y0, color_fn, t)
        for ch, x in zip(mm, (8, 12)):
            draw_char(g, ch, x, y0, minute_color_fn, t)
        if now.microsecond < 500_000:    # colon blinks once a second
            g.set(7, y0 + 1, (180, 180, 180))
            g.set(7, y0 + 3, (180, 180, 180))
        seconds_bar(g, now.second, scale(color_fn(0, ROWS - 1, t), 0.25))
    return frame


def clock_stacked(color_fn, minute_color_fn, now_fn: Callable[[], datetime], use_24h=False):
    def frame(g, t, dt):
        now = now_fn()
        hour = now.hour if use_24h else (now.hour % 12 or 12)
        g.clear()
        for i, ch in enumerate(f"{hour:02d}"):          # hours on rows 0-4
            draw_char(g, ch, 4 + i * 4, 0, color_fn, t)
        for i, ch in enumerate(f"{now.minute:02d}"):    # minutes on rows 5-9
            draw_char(g, ch, 4 + i * 4, 5, minute_color_fn, t)
        # side bars fill bottom->top over the minute (1 row = 6 seconds)
        filled = now.second // 6 + 1
        dim = scale(color_fn(0, 0, t), 0.25)
        for y in range(ROWS - filled, ROWS):
            g.set(1, y, dim)
            g.set(COLS - 2, y, dim)
    return frame


def number(color_fn, n):
    def frame(g, t, dt):
        g.clear()
        draw_number(g, n, color_fn, t)
    return frame


def draw_time(g, left, right, color_fn, right_color_fn, t, colon=True):
    """Two 2-character groups with a colon between them: "LL:RR" on rows 2-6."""
    for ch, x in zip(left, (0, 4)):
        draw_char(g, ch, x, 2, color_fn, t)
    for ch, x in zip(right, (8, 12)):
        draw_char(g, ch, x, 2, right_color_fn, t)
    if colon:
        g.set(7, 3, (180, 180, 180))
        g.set(7, 5, (180, 180, 180))


def timer(color_fn, second_color_fn, countdown_fn):
    """A countdown. countdown_fn returns ("running" | "paused", seconds left) or None.

    H:MM with an hour or more left, MM:SS under an hour, big seconds for the
    last 99, flashing for the last 10. A paused timer is dim and pulses slowly.
    """
    def frame(g, t, dt):
        g.clear()
        showing = countdown_fn()
        if showing is None:
            return
        state, left = showing
        secs = max(0, math.ceil(left))
        if secs >= 3600:
            hours = min(99, secs // 3600)
            draw_time(g, f"{hours:2d}", f"{secs % 3600 // 60:02d}", color_fn, second_color_fn, t,
                      colon=state == "paused" or int(t * 2) % 2 == 0)
        elif secs > 99:
            draw_time(g, f"{secs // 60:2d}", f"{secs % 60:02d}", color_fn, second_color_fn, t)
        else:
            draw_number(g, secs, color_fn, t)
        if state == "paused":
            g.fade(0.3 + 0.15 * math.sin(t * 2))
        elif secs <= 10 and int(t * 4) % 2:
            g.fade(0.12)
    return frame


def timer_done(g, t, dt):
    """The hub is ringing for a finished timer: bright rings behind a flashing 0."""
    for y in range(ROWS):
        for x in range(COLS):
            r = math.hypot(x - 7, y - 4.5)
            v = 0.5 + 0.5 * math.sin(r * 1.3 - t * 10)
            g.set(x, y, scale(hsv(t * 0.4 + r * 0.05), 0.6 * v * v))
    if int(t * 3) % 2 == 0:
        draw_char(g, "0", 4, 0, lambda x, y, t: (255, 255, 255), t, size=2)
