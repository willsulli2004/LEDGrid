"""The pattern registry.

To add a pattern, add a function to any module in this folder (or a new
module) and decorate it. Nothing else needs to change: every module here is
imported automatically, and the Home Assistant effect list is built from the
registry.

    from . import pattern

    @pattern("stripes", "Diagonal stripes in the chosen colour", uses_color=True)
    def stripes(ctx):
        def frame(g, t, dt):
            ...draw with g.set(x, y, colour)...
        return frame

The factory gets a Context and returns frame(grid, t, dt): t is seconds since
the pattern started, dt is seconds since the last frame. Both are already
scaled by the speed setting.
"""

import importlib
import math
import pkgutil
from dataclasses import dataclass, field
from typing import Callable

from ..color import RGB, scale
from ..grid import Grid
from ..layout import COLS, ROWS
from ..palettes import sampler

REF_FPS = 40  # fade rates are written per frame at this rate, then scaled by dt

Frame = Callable[[Grid, float, float], None]


class Context:
    """What a pattern may read while it runs. Both follow Home Assistant live."""

    def __init__(self, color: RGB = (255, 120, 0)) -> None:
        self.color: RGB = color                                  # the chosen colour
        self.palette: Callable[[float], RGB] = sampler("rainbow")  # palette(pos), pos wraps at 1


@dataclass(frozen=True)
class PatternInfo:
    name: str
    description: str
    factory: Callable[[Context], Frame]
    uses_color: bool = False
    uses_palette: bool = False
    params: dict = field(default_factory=dict)


REGISTRY: dict[str, PatternInfo] = {}


def pattern(name: str, description: str, uses_color: bool = False,
            uses_palette: bool = False, **params):
    def register(factory: Callable[[Context], Frame]):
        if name in REGISTRY:
            raise ValueError(f"two patterns are named {name!r}")
        REGISTRY[name] = PatternInfo(name, description, factory, uses_color, uses_palette, params)
        return factory
    return register


def create(name: str, ctx: Context) -> Frame:
    return REGISTRY[name].factory(ctx)


def names() -> list[str]:
    return list(REGISTRY)


# ---- helpers for pattern authors -------------------------------------------
class Ticker:
    """Runs a simulation at its own rate: `for _ in range(tick.due(dt)): step()`."""

    def __init__(self, interval: float) -> None:
        self.interval = interval
        self.acc = 0.0

    def due(self, dt: float) -> int:
        self.acc += dt
        n = int(self.acc / self.interval)
        self.acc -= n * self.interval
        return min(n, 5)                 # after a stall, do not try to catch up


def glow(g: Grid, cx: float, cy: float, color: RGB, spread: float = 0.6) -> None:
    """Add a soft dot centred on a position between pixels."""
    for y in range(max(0, int(cy) - 2), min(ROWS, int(cy) + 3)):
        for x in range(max(0, int(cx) - 2), min(COLS, int(cx) + 3)):
            k = math.exp(-((x - cx) ** 2 + (y - cy) ** 2) / spread)
            if k > 0.02:
                g.add(x, y, scale(color, k))


for _module in sorted(m.name for m in pkgutil.iter_modules(__path__)):
    importlib.import_module(f"{__name__}.{_module}")
