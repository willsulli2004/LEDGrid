"""Pretend sessions, to try the screens without Home Assistant (`ledgrid test-session`).

sample(phase, start, now) is the message Home Assistant would send. A phase that ends
starts over, until the test is switched off or its time is up.
"""

ORANGE, BLUE, RED = [255, 120, 0], [60, 110, 255], [160, 0, 0]
STATS = {"stretch": {"streak": 12, "week": [1, 1, 0, 1, 0, 0, 0], "month": 18},
         "meditation": {"streak": 9, "week": [0, 1, 0, 1, 0, 0, 0], "month": 7}}

# phase: how long it lasts, colour, brightness, share of the routine done
SAMPLES = {
    "ready": (30, ORANGE, 128, 0.0),
    "position": (10, ORANGE, 128, 0.42),
    "stretch": (110, ORANGE, 128, 0.42),     # over 99 s, so M:SS shows first
    "ask": (60, ORANGE, 128, 1.0),
    "settle": (30, BLUE, 64, 0.0),
    "breathe": (300, BLUE, 64, 0.0),
    "quiet": (540, RED, 20, 0.0),
    "ending": (30, BLUE, 64, 0.0),
    "end": (10, ORANGE, 128, 1.0),
}


def sample(phase: str, start: float, now: float, paused: bool = False) -> dict:
    seconds, color, brightness, progress = SAMPLES[phase]
    began = start if paused else start + (now - start) // seconds * seconds
    return {
        "phase": phase, "name": "Child's pose", "paused": paused,
        "ends_epoch": None if paused else began + seconds,
        "seconds_left": seconds * 0.4 if paused else None,
        "progress": progress, "color": color, "brightness": brightness,
        "started_epoch": began, "in_s": 4, "out_s": 6,
        "stats": STATS if phase == "end" else None,
    }
