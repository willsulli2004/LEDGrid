"""Colour helpers shared by the grid, the patterns and the digits."""

import colorsys

RGB = tuple[float, float, float]

GAMMA = 2.2  # makes fades look smooth on real LEDs
GAMMA_TABLE = [round(255 * (i / 255) ** GAMMA) for i in range(256)]


def hsv(h: float, s: float = 1.0, v: float = 1.0) -> RGB:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return (r * 255, g * 255, b * 255)


def scale(c: RGB, k: float) -> RGB:
    return (c[0] * k, c[1] * k, c[2] * k)


def mix(a: RGB, b: RGB, k: float) -> RGB:
    """a at k=0, b at k=1."""
    return (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k)


def gradient(stops: list[RGB], pos: float) -> RGB:
    """Colour along a list of stops; pos 0 is the first stop, 1 the last (no wrap)."""
    p = min(max(pos, 0.0), 1.0) * (len(stops) - 1)
    i = min(int(p), len(stops) - 2)
    return mix(stops[i], stops[i + 1], p - i)


def contrast(c: RGB) -> RGB:
    """A colour that stands apart from c: the opposite hue, or a dim version of white/grey."""
    h, s, v = colorsys.rgb_to_hsv(*(min(max(x, 0), 255) / 255 for x in c))
    return scale(c, 0.2) if s < 0.1 else hsv(h + 0.5, s, v)


def clamp(v: float) -> int:
    return 0 if v < 0 else 255 if v > 255 else int(v)


def parse_rgb(value) -> tuple[int, int, int]:
    """Accept {"r":..,"g":..,"b":..}, [r, g, b] or a hex string like ff8800."""
    if isinstance(value, dict):
        parts = [value["r"], value["g"], value["b"]]
    elif isinstance(value, str):
        text = value.lstrip("#")
        if len(text) != 6:
            raise ValueError(f"not a hex colour: {value!r}")
        parts = [int(text[i:i + 2], 16) for i in (0, 2, 4)]
    else:
        parts = list(value)
        if len(parts) != 3:
            raise ValueError(f"not a colour: {value!r}")
    return tuple(clamp(float(p)) for p in parts)  # type: ignore[return-value]
