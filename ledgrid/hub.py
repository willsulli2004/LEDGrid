"""What the Smart Home Hub's alarms and timers are doing right now.

The grid sets no alarms or timers of its own. It follows the hub's MQTT
messages and shows them:

    hub/alarm/start     {"alarm_id": "...", "ts": "<ISO 8601 UTC>"}
    hub/alarm/stop      {"alarm_id": "...", "reason": "...", "ts": "..."}
    hub/alarm/schedule  {"next_epoch": 1795618800 | null, ...}          (retained)
    hub/timer/state     {"timers": [...], "ringing": false, "ts": "..."}  (retained)

A timer in hub/timer/state is either
    {"id": "...", "name": "pizza", "state": "running", "ends_epoch": 1795618800}
or  {"id": "...", "name": "pizza", "state": "paused", "seconds_left": 240}.
"ringing" is true while the hub rings for a finished timer.

Running timers carry the moment they end, so the grid counts down by its own
clock and the hub sends a message only when something changes.
"""

import time
from datetime import datetime
from typing import Callable

ALARM_START_MAX_AGE = 60.0   # seconds; an older start is a stale delivery
PAST_END_GRACE = 3.0         # seconds a finished countdown stays at 0 waiting for the ring


def _epoch(ts) -> float | None:
    """ISO 8601 with a Z or an offset -> seconds since 1970. None if absent or unreadable."""
    if not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class HubState:
    def __init__(self, wall: Callable[[], float] = time.time,
                 alarm_timeout: float = 35 * 60, ring_timeout: float = 30 * 60) -> None:
        self._wall = wall
        self.alarm_timeout = alarm_timeout   # stop showing an alarm if no stop ever arrives
        self.ring_timeout = ring_timeout     # the same for a timer's ring
        self.alarm_id: str | None = None
        self._alarm_since: float | None = None
        self.next_alarm_epoch: float | None = None
        self.timers: list[dict] = []
        self._ring_since: float | None = None

    # ---- messages ----------------------------------------------------------
    def alarm_start(self, data: dict) -> None:
        sent = _epoch(data.get("ts"))
        if sent is not None and self._wall() - sent > ALARM_START_MAX_AGE:
            raise ValueError("alarm start is more than 60 s old")
        alarm_id = str(data.get("alarm_id") or "")
        if self.alarm_ringing() and alarm_id == self.alarm_id:
            return                           # a repeated delivery changes nothing
        self.alarm_id = alarm_id
        self._alarm_since = self._wall()

    def alarm_stop(self, data: dict) -> None:
        stopped = str(data.get("alarm_id") or "")
        if stopped and self.alarm_id and stopped != self.alarm_id:
            return                           # a stop for some earlier alarm
        self._alarm_since = None

    def schedule(self, data: dict) -> None:
        value = data.get("next_epoch")
        self.next_alarm_epoch = None if value is None else float(value)

    def timer_state(self, data: dict) -> None:
        timers = []
        for item in data.get("timers") or []:
            state = item["state"]
            if state == "running":
                timers.append({"state": state, "ends_epoch": float(item["ends_epoch"]),
                               "name": str(item.get("name") or "")})
            elif state == "paused":
                timers.append({"state": state, "seconds_left": max(0.0, float(item["seconds_left"])),
                               "name": str(item.get("name") or "")})
            else:
                raise ValueError(f"unknown timer state {state!r}")
        self.timers = timers
        if data.get("ringing"):
            if self._ring_since is None:
                self._ring_since = self._wall()
        else:
            self._ring_since = None

    # ---- what to show ------------------------------------------------------
    def alarm_ringing(self) -> bool:
        if self._alarm_since is None:
            return False
        if self._wall() - self._alarm_since > self.alarm_timeout:
            self._alarm_since = None
            return False
        return True

    def timer_ringing(self) -> bool:
        if self._ring_since is None:
            return False
        return self._wall() - self._ring_since <= self.ring_timeout

    def countdown(self) -> tuple[str, float] | None:
        """("running" | "paused", seconds left) for the timer to show, or None.

        With several timers it is the running one that ends first; a paused
        timer shows only when none is running.
        """
        now = self._wall()
        running = [t["ends_epoch"] - now for t in self.timers if t["state"] == "running"]
        running = [left for left in running if left > -PAST_END_GRACE]
        if running:
            return ("running", max(0.0, min(running)))
        paused = [t["seconds_left"] for t in self.timers if t["state"] == "paused"]
        if paused:
            return ("paused", min(paused))
        return None

    def summary(self) -> str:
        if self.alarm_ringing():
            return "alarm ringing"
        if self.timer_ringing():
            return "timer ringing"
        showing = self.countdown()
        return f"timer {showing[0]}" if showing else "idle"
