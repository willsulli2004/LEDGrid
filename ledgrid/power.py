"""Per-frame current limiter.

The estimate is made on the values actually sent to the bulbs (after gamma and
brightness): a bulb at full white draws about `ma_per_bulb`, and the draw
scales with the sum of its three channels. Every bulb also draws a small idle
current even when dark.
"""

from typing import Sequence

RGB = tuple[int, int, int]


def estimate_amps(
    pixels: Sequence[RGB], ma_per_bulb: float = 60.0, idle_ma_per_bulb: float = 1.0
) -> float:
    """Estimated current of one frame, in amps."""
    lit = sum(r + g + b for r, g, b in pixels) / (3 * 255) * ma_per_bulb
    return (lit + len(pixels) * idle_ma_per_bulb) / 1000.0


def limit_current(
    pixels: Sequence[RGB],
    max_amps: float,
    ma_per_bulb: float = 60.0,
    idle_ma_per_bulb: float = 1.0,
) -> tuple[list[RGB], float]:
    """Scale a frame down so its estimated current stays at or under max_amps.

    Returns the frame and the scale that was applied (1.0 = unchanged). The
    idle current cannot be scaled, so if it alone exceeds the limit the frame
    is blanked.
    """
    idle = len(pixels) * idle_ma_per_bulb / 1000.0
    total = estimate_amps(pixels, ma_per_bulb, idle_ma_per_bulb)
    if total <= max_amps:
        return list(pixels), 1.0
    budget = max_amps - idle
    if budget <= 0:
        return [(0, 0, 0)] * len(pixels), 0.0
    scale = budget / (total - idle)
    # int() rounds down, so the result can never exceed the budget.
    return [(int(r * scale), int(g * scale), int(b * scale)) for r, g, b in pixels], scale
