"""Decides what the grid shows.

Priority, highest first:
    alarm ringing -> timer finished -> stretch or meditation session
    -> temporary number -> timer countdown -> a team's game -> user mode.

Alarms and a finished timer show even when the display is switched off, since
they are alerts. So does a session. A countdown or a game shows only while the display is on. When any of
them ends, whatever was showing before comes back: the user's mode and power
state are never changed by them.
"""

import time
from enum import Enum
from typing import Callable


class Mode(str, Enum):
    EFFECT = "effect"
    CLOCK = "clock"
    NUMBER = "number"
    SPORTS = "sports"              # the scoreboard, also between games
    DRAWING = "drawing"            # a frame sent to the API, held until the mode changes


class Showing(str, Enum):
    ALARM = "alarm"
    TIMER_DONE = "timer_done"
    SESSION = "session"
    NUMBER = "number"
    TIMER = "timer"
    EFFECT = "effect"
    CLOCK = "clock"
    SPORTS = "sports"
    DRAWING = "drawing"
    OFF = "off"


class ModeManager:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.mode = Mode.EFFECT
        self.power = True
        self.alarm_ringing = False
        self.timer_done = False
        self.session_active = False    # Home Assistant is running a session
        self.timer_active = False      # a countdown is running or paused
        self.game_on = False           # one of the teams is playing, or just finished
        self._temp_number_until: float | None = None

    def set_mode(self, mode: Mode) -> None:
        self.mode = Mode(mode)
        self._temp_number_until = None

    def show_number_for(self, seconds: float) -> None:
        """Show the number for a while, then go back to the user's mode."""
        self._temp_number_until = self._clock() + seconds

    def temp_number_active(self) -> bool:
        if self._temp_number_until is None:
            return False
        if self._clock() >= self._temp_number_until:
            self._temp_number_until = None
            return False
        return True

    def showing(self) -> Showing:
        if self.alarm_ringing:
            return Showing.ALARM
        if self.timer_done:
            return Showing.TIMER_DONE
        if self.session_active:
            return Showing.SESSION
        if not self.power:
            return Showing.OFF
        if self.temp_number_active():
            return Showing.NUMBER
        if self.timer_active:
            return Showing.TIMER
        if self.game_on:
            return Showing.SPORTS
        return Showing(self.mode.value)
