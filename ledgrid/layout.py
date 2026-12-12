"""Physical layout of the grid.

Bulb 0 is the bottom-left corner. The bottom row runs left to right, the next
row up runs right to left, and so on (serpentine). Bulb 149 is the top-left
corner. Drawing code uses screen coordinates: (0, 0) is the top-left.
"""

COLS = 15
ROWS = 10
NUM_PIXELS = COLS * ROWS


def xy_to_index(x: int, y: int) -> int:
    """Return the bulb index for screen position (x, y)."""
    row = ROWS - 1 - y  # 0 = bottom row
    return row * COLS + x if row % 2 == 0 else row * COLS + (COLS - 1 - x)
