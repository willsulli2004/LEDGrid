"""Pretend games, to see every screen without waiting for one."""

from dataclasses import replace
from typing import Callable

from . import Game, Side, State
from .nhl import COLORS

_US = Side("VGK", COLORS["VGK"], score=2, shots=19, hits=14, blocks=9, faceoffs=21)
_THEM = Side("SJS", COLORS["SJS"], score=1, shots=14, hits=17, blocks=6, faceoffs=16)
_LIVE = Game("", State.LIVE, 0.0, _US, _THEM, period=2, clock=754.0, clock_running=True)

SAMPLES = {
    "live": _LIVE,
    "goal": _LIVE,                             # scores after two seconds, see below
    "power-play": replace(_LIVE, them=replace(_THEM, skaters=4), power_play_left=60.0),
    "penalty-kill": replace(_LIVE, us=replace(_US, skaters=4), power_play_left=60.0),
    "stoppage": replace(_LIVE, clock_running=False, long_stop=True),
    "last-minutes": replace(_LIVE, period=3, clock=125.0),
    "break": replace(_LIVE, intermission=True, clock=900.0),
    "drop": replace(_LIVE, intermission=True, clock=30.0),
    "overtime": replace(_LIVE, period=4, period_type="OT", clock=185.0,
                        us=replace(_US, skaters=3), them=replace(_THEM, score=2, skaters=3)),
    "away": replace(_LIVE, home=False),
    "win": replace(_LIVE, state=State.FINAL, period=3, us=replace(_US, score=4)),
    "loss": replace(_LIVE, state=State.FINAL, period=3, them=replace(_THEM, score=4)),
    "next": replace(_LIVE, state=State.NEXT),
}


def sample(kind: str, start: float) -> Callable[[float], Game]:
    """The pretend game, as a function of the time now."""
    if kind not in SAMPLES:
        raise ValueError(f"unknown test game {kind!r}")
    game = replace(SAMPLES[kind], id=f"test-{start}", at=start, ended_at=start,
                   start=start + 3600 if kind == "next" else start - 3600)

    def at(now: float) -> Game:
        if kind == "goal" and now >= start + 2:
            return replace(game, us=replace(game.us, score=3), scorer=61, clock_running=False)
        return game
    return at
