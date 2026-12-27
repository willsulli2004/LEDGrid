"""The frame buffer and the outputs it can be sent to.

Patterns draw into the Grid in screen coordinates with values 0-255. show()
turns the buffer into what the bulbs get: gamma correction, then brightness
(the user's setting times the hard cap), then the current limiter.
"""

import sys

from .color import GAMMA_TABLE, RGB, clamp, scale
from .layout import COLS, NUM_PIXELS, ROWS, xy_to_index
from .power import limit_current


class NullOutput:
    """Keeps the last frame in memory. For tests and frame timing."""

    def __init__(self) -> None:
        self.frame: list[tuple[int, int, int]] = []

    def write(self, frame, grid) -> None:
        self.frame = frame

    def close(self) -> None:
        pass


class SimOutput:
    """Truecolor preview in the terminal. Needs no hardware."""

    def __init__(self) -> None:
        sys.stdout.write("\x1b[2J\x1b[?25l")  # clear screen, hide cursor

    def write(self, frame, grid) -> None:
        k = grid.brightness
        out = ["\x1b[H"]
        for y in range(ROWS):
            for x in range(COLS):
                r, g, b = (clamp(v * k) for v in grid.buf[y][x])
                out.append(f"\x1b[38;2;{r};{g};{b}m██")
            out.append("\x1b[0m\n")
        sys.stdout.write("".join(out))
        sys.stdout.flush()

    def close(self) -> None:
        sys.stdout.write("\x1b[0m\x1b[?25h")
        sys.stdout.flush()


class NeoPixelOutput:
    """The real bulbs, through Adafruit's PIO driver for the Raspberry Pi 5."""

    def __init__(self, pin_name: str) -> None:
        import board
        import neopixel
        # Brightness stays 1.0 here: the Grid applies it, so the current
        # limiter sees the values the bulbs really get.
        self.px = neopixel.NeoPixel(
            getattr(board, pin_name), NUM_PIXELS,
            brightness=1.0, auto_write=False, pixel_order=neopixel.RGB,
        )

    def write(self, frame, grid) -> None:
        px = self.px
        for i, c in enumerate(frame):
            px[i] = c
        px.show()

    def close(self) -> None:
        pass


class Grid:
    def __init__(self, output, max_brightness: float = 0.5, max_amps: float = 1.0,
                 ma_per_bulb: float = 60.0, idle_ma_per_bulb: float = 1.0) -> None:
        self.output = output
        self.max_brightness = max_brightness
        self.max_amps = max_amps
        self.ma_per_bulb = ma_per_bulb
        self.idle_ma_per_bulb = idle_ma_per_bulb
        self.brightness = 1.0     # the user's setting, 0..1, applied under the cap
        self.limiter_scale = 1.0  # what the current limiter did to the last frame
        self.buf: list[list[RGB]] = [[(0.0, 0.0, 0.0)] * COLS for _ in range(ROWS)]

    def set(self, x: int, y: int, c: RGB) -> None:
        if 0 <= x < COLS and 0 <= y < ROWS:
            self.buf[y][x] = c

    def add(self, x: int, y: int, c: RGB) -> None:
        if 0 <= x < COLS and 0 <= y < ROWS:
            o = self.buf[y][x]
            self.buf[y][x] = (o[0] + c[0], o[1] + c[1], o[2] + c[2])

    def fill(self, c: RGB) -> None:
        for y in range(ROWS):
            self.buf[y] = [c] * COLS

    def clear(self) -> None:
        self.fill((0.0, 0.0, 0.0))

    def fade(self, k: float) -> None:
        for y in range(ROWS):
            self.buf[y] = [scale(c, k) for c in self.buf[y]]

    def hex_pixels(self) -> list[str]:
        """The buffer as #RRGGBB, row by row from the top-left, before gamma and brightness."""
        return ["#%02X%02X%02X" % (clamp(r), clamp(g), clamp(b))
                for row in self.buf for r, g, b in row]

    def strand_frame(self) -> list[tuple[int, int, int]]:
        """The buffer as the bulbs get it, in strand order."""
        k = min(1.0, max(0.0, self.brightness)) * self.max_brightness
        gt = GAMMA_TABLE
        frame: list[tuple[int, int, int]] = [(0, 0, 0)] * NUM_PIXELS
        for y in range(ROWS):
            row = self.buf[y]
            for x in range(COLS):
                r, g, b = row[x]
                frame[xy_to_index(x, y)] = (
                    int(gt[clamp(r)] * k), int(gt[clamp(g)] * k), int(gt[clamp(b)] * k))
        frame, self.limiter_scale = limit_current(
            frame, self.max_amps, self.ma_per_bulb, self.idle_ma_per_bulb)
        return frame

    def show(self) -> None:
        self.output.write(self.strand_frame(), self)

    def off(self) -> None:
        self.clear()
        self.show()
        self.output.close()
