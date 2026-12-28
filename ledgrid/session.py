"""The stretch and meditation session that Home Assistant is running right now.

Home Assistant keeps the session's clock. The grid only draws what it is told:

    ledgrid/session/set   {"phase": "stretch", "name": "Child's pose", ...}   (not retained)

Each message is the whole picture. It comes at every change and every 10 s, and the
session is dropped after 30 s without one, so the grid cannot get stuck in it.
The fields are described in the README, "Stretch and meditation sessions".
"""

import math
import time
from typing import Callable

from .color import parse_rgb

DROP_AFTER = 30.0            # seconds without a message
RESEND = 10.0                # seconds between the messages of a pretend session
TEST_SECONDS = 600.0         # a pretend session ends by itself

PHASES = ("ready", "position", "stretch", "ask", "settle", "breathe", "quiet", "ending", "end")
NONE = "none"                # the phase that says the session is over
TIMED = ("ready", "position", "stretch", "quiet")     # these show the time left
PARTS = ("stretch", "meditation")
BREATH_MIN, BREATH_MAX = 0.5, 60.0
MAX_NAME = 60


def _number(value) -> float:
    """A real number: a NaN or an infinity would stop the display later, while drawing."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{value!r} is not a usable number")
    return number


def _optional(value) -> float | None:
    return None if value is None else _number(value)


def _breath(value) -> float:
    seconds = _number(value)
    if not BREATH_MIN <= seconds <= BREATH_MAX:
        raise ValueError(f"a breath of {seconds} s is not between {BREATH_MIN} and {BREATH_MAX}")
    return seconds


def _stats(data: dict) -> dict:
    """{"streak", "week", "month"} for both parts."""
    found = {}
    for part in PARTS:
        numbers = data[part]
        week = [bool(day) for day in numbers["week"]]
        if len(week) != 7:
            raise ValueError(f"a week has 7 days, not {len(week)}")
        found[part] = {"streak": max(0, int(numbers["streak"])), "week": week,
                       "month": max(0, int(numbers["month"]))}
    return found


class Session:
    def __init__(self, wall: Callable[[], float] = time.time,
                 mono: Callable[[], float] = time.monotonic) -> None:
        self._wall, self._mono = wall, mono
        self._heard: float | None = None     # when the last message came; None = no session
        self._held: float | None = None      # the phase's age when it was paused
        self.phase = NONE
        self.name = ""
        self.paused = False
        self.progress = 0.0
        self.color = (0, 0, 0)
        self.brightness = 1                  # 1..255, under the cap like the light's own
        self.in_s, self.out_s = 4.0, 6.0
        self.stats: dict | None = None
        self._ends: float | None = None
        self._left: float | None = None
        self._started = 0.0

    def message(self, data: dict) -> None:
        """Take a message. A bad one raises and changes nothing."""
        phase = data["phase"]
        if phase == NONE:
            self.clear()
            return
        if phase not in PHASES:
            raise ValueError(f"unknown session phase {phase!r}")
        paused = data.get("paused", False)
        if not isinstance(paused, bool):
            raise ValueError(f"paused must be true or false, not {paused!r}")
        ends, left = _optional(data.get("ends_epoch")), _optional(data.get("seconds_left"))
        if phase in TIMED and (left if paused else ends) is None:
            raise ValueError(f"{phase} needs {'seconds_left' if paused else 'ends_epoch'}")
        started = _optional(data.get("started_epoch"))
        same = self.active() and self.phase == phase
        if started is None:
            started = self._started if same else self._wall()
        new = {
            "phase": phase, "paused": paused, "_ends": ends, "_left": left, "_started": started,
            "name": str(data.get("name") or "")[:MAX_NAME],
            "progress": min(1.0, max(0.0, _number(data.get("progress") or 0))),
            "color": parse_rgb(data["color"]),
            "brightness": max(1, min(255, int(data["brightness"]))),
            "in_s": _breath(data["in_s"]) if phase == "breathe" else self.in_s,
            "out_s": _breath(data["out_s"]) if phase == "breathe" else self.out_s,
            "stats": _stats(data["stats"]) if phase == "end" else None,
        }
        if not paused:
            held = None
        elif same and self._held is not None:
            held = self._held                # still the same pause
        else:
            held = max(0.0, self._wall() - started)
        # Everything is valid: apply it.
        self.__dict__.update(new)
        self._held = held
        self._heard = self._mono()

    def clear(self) -> None:
        self._heard = self._held = None
        self.phase = NONE

    def active(self) -> bool:
        if self._heard is not None and self._mono() - self._heard >= DROP_AFTER:
            self.clear()
        return self._heard is not None

    def seconds_left(self) -> float:
        left = self._left if self.paused else None if self._ends is None else self._ends - self._wall()
        return max(0.0, left or 0.0)

    def elapsed(self) -> float:
        """Seconds the phase has run. It stands still during a pause."""
        return self._held if self._held is not None else max(0.0, self._wall() - self._started)
