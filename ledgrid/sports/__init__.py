"""Live games for the grid.

    nhl.py          reads the NHL's public feed and turns it into a Game
    tracker.py      polls for the teams in the config, in its own thread
    scoreboard.py   draws a Game

Everything after the league module works on Game only, so another sport is a new
module with `schedule(team, fetch)` and `live(game, fetch, now)`, listed in LEAGUES.
"""

from dataclasses import dataclass
from enum import Enum

RGB = tuple[int, int, int]


class State(str, Enum):
    NEXT = "next"                  # not started
    LIVE = "live"                  # from the first face-off to the end, breaks included
    FINAL = "final"


@dataclass(frozen=True)
class Side:
    abbrev: str
    color: RGB
    score: int = 0
    shots: int = 0
    hits: int = 0
    blocks: int = 0
    faceoffs: int = 0              # won
    skaters: int = 5
    goalie: bool = True            # False = pulled for an extra skater


@dataclass(frozen=True)
class Game:
    id: str
    state: State
    start: float                   # seconds since 1970
    us: Side
    them: Side
    home: bool = True              # we are the home team
    period: int = 0
    period_type: str = "REG"       # REG, OT or SO (shootout)
    intermission: bool = False     # the clock then counts down the break
    clock: float = 0.0             # seconds left, as of `at`
    clock_running: bool = False
    power_play_left: float | None = None   # seconds, as of `at`; None = even strength
    scorer: int | None = None      # the number of whoever scored our latest goal
    long_stop: bool = False        # a TV timeout, an injury, a review...
    at: float = 0.0                # when the league's data was true, seconds since 1970
    ended_at: float | None = None  # when the tracker saw it end; None = it did not see it

    def clock_left(self, now: float) -> float:
        """The game clock now: it keeps running between two polls."""
        gone = max(0.0, now - self.at) if self.clock_running else 0.0
        return max(0.0, self.clock - gone)

    def power_play_seconds(self, now: float) -> float:
        """Seconds left of a power play, 0 if there is none. Stands still with the clock."""
        if self.power_play is None:
            return 0.0
        gone = max(0.0, now - self.at) if self.clock_running else 0.0
        return max(0.0, self.power_play_left - gone)

    @property
    def left(self) -> Side:
        """The home team is on the left of the scoreboard."""
        return self.us if self.home else self.them

    @property
    def right(self) -> Side:
        return self.them if self.home else self.us

    @property
    def power_play(self) -> str | None:
        """Who has more skaters because of a penalty: "us", "them" or None."""
        if self.power_play_left is None:
            return None
        # A pulled goalie adds a skater; that is not a power play.
        us = self.us.skaters - (not self.us.goalie)
        them = self.them.skaters - (not self.them.goalie)
        return "us" if us > them else "them" if them > us else None

    def summary(self) -> str:
        """One line for Home Assistant. No clock, so it changes only when the game does."""
        teams = (f"{self.us.abbrev} {'vs' if self.home else 'at'} {self.them.abbrev}")
        if self.state is State.NEXT:
            return f"next: {teams}"
        score = f"{teams} {self.us.score}-{self.them.score}"
        if self.state is State.FINAL:
            return f"{score} final"
        where = self.period_type if self.period_type != "REG" else f"period {self.period}"
        if self.intermission:
            return f"{score} after {where}"
        edge = {"us": f", {self.us.abbrev} power play", "them": f", {self.them.abbrev} power play"}
        return f"{score} {where}" + edge.get(self.power_play, "")
