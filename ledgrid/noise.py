"""Smooth 3D value noise, for patterns that need organic motion."""

import math
import random

_rng = random.Random(1234)
_P = list(range(256))
_rng.shuffle(_P)
_P += _P


def _hash(x: int, y: int, z: int) -> float:
    return _P[_P[_P[x & 255] + (y & 255)] + (z & 255)] / 255


def _smooth(t: float) -> float:
    return t * t * (3 - 2 * t)


def noise3(x: float, y: float, z: float) -> float:
    """Returns 0..1, changing smoothly with x, y and z."""
    xi, yi, zi = math.floor(x), math.floor(y), math.floor(z)
    u, v, w = _smooth(x - xi), _smooth(y - yi), _smooth(z - zi)

    def plane(k: int) -> float:
        a = _hash(xi, yi, k) + (_hash(xi + 1, yi, k) - _hash(xi, yi, k)) * u
        b = _hash(xi, yi + 1, k) + (_hash(xi + 1, yi + 1, k) - _hash(xi, yi + 1, k)) * u
        return a + (b - a) * v

    near, far = plane(zi), plane(zi + 1)
    return near + (far - near) * w
