"""The stretch and meditation session: Home Assistant runs it, the grid draws it."""

import json

import pytest

from ledgrid import digits, mqtt
from ledgrid.config import Config
from ledgrid.engine import Engine
from ledgrid.grid import Grid, NullOutput
from ledgrid.layout import COLS, ROWS
from ledgrid.modes import Showing

T0 = 1_800_000_000.0     # an arbitrary "now"
STATS = {"stretch": {"streak": 12, "week": [1, 1, 0, 1, 0, 0, 0], "month": 18},
         "meditation": {"streak": 9, "week": [0, 1, 0, 1, 0, 0, 0], "month": 7}}


class Clock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


class Rig:
    """An engine whose wall clock and steady clock move together."""

    def __init__(self):
        self.wall, self.mono = Clock(T0), Clock()
        self.engine = Engine(Config(), Grid(NullOutput()), wall=self.wall, mono=self.mono)
        self.grid = self.engine.grid

    def wait(self, seconds):
        self.wall.now += seconds
        self.mono.now += seconds

    def send(self, phase, left=20.0, **fields):
        """A message as Home Assistant sends it, `left` seconds before the phase ends."""
        paused = fields.get("paused", False)
        data = {"phase": phase, "name": "Child's pose", "paused": paused,
                "ends_epoch": None if paused else self.wall.now + left,
                "seconds_left": left if paused else None, "progress": 0.0,
                "color": [255, 120, 0], "brightness": 128, "started_epoch": self.wall.now,
                "in_s": 4, "out_s": 6, "stats": STATS if phase == "end" else None, **fields}
        return self.engine.handle(mqtt.parse_command(
            self.engine.cfg, "ledgrid/session/set", json.dumps(data)))

    def show(self, dt=0.025):
        self.engine.render(dt)
        return self.engine.showing

    def lit(self):
        return {(x, y) for y in range(ROWS) for x in range(COLS) if any(self.grid.buf[y][x])}

    def bulbs(self):
        """What the bulbs get, after gamma, brightness and the limiter."""
        return self.grid.output.frame


@pytest.fixture
def rig():
    return Rig()


# --- when it shows ------------------------------------------------------------

def test_the_topic_is_subscribed_and_showing_reports_it(rig):
    assert "ledgrid/session/set" in mqtt.command_topics(rig.engine.cfg)
    assert rig.send("stretch") is None and rig.show() is Showing.SESSION
    state = mqtt.state_messages(rig.engine.cfg, rig.engine)
    assert state["ledgrid/showing/state"] == "session" and state["ledgrid/mode/state"] == "effect"
    for payload in ("not json", "[1]", "null"):
        assert mqtt.parse_command(rig.engine.cfg, "ledgrid/session/set", payload) is None


def test_priority_under_the_alarms_and_above_everything_else(rig):
    engine = rig.engine
    engine.handle({"cmd": "mode", "mode": "clock"})
    engine.handle({"cmd": "test_game", "kind": "live"})
    assert rig.show() is Showing.SPORTS
    engine.handle({"cmd": "hub_timer", "data": {"timers": [
        {"state": "running", "ends_epoch": T0 + 500}]}})
    assert rig.show() is Showing.TIMER
    engine.handle({"cmd": "number", "value": 7, "seconds": 300})
    assert rig.show() is Showing.NUMBER
    rig.send("stretch")
    assert rig.show() is Showing.SESSION              # above number, countdown and game
    engine.handle({"cmd": "hub_timer", "data": {"timers": [], "ringing": True}})
    assert rig.show() is Showing.TIMER_DONE           # a finished timer is above it
    engine.handle({"cmd": "hub_alarm_start", "data": {"alarm_id": "a"}})
    assert rig.show() is Showing.ALARM
    engine.handle({"cmd": "hub_alarm_stop", "data": {}})
    engine.handle({"cmd": "hub_timer", "data": {"timers": [], "ringing": False}})
    assert rig.show() is Showing.SESSION              # and the session comes back
    rig.send("none")
    assert rig.show() is Showing.NUMBER


def test_a_grid_that_was_off_shows_it_and_goes_dark_again(rig):
    rig.engine.handle({"cmd": "light", "state": "OFF"})
    assert rig.show() is Showing.OFF
    rig.send("stretch")
    assert rig.show() is Showing.SESSION
    light = json.loads(mqtt.state_messages(rig.engine.cfg, rig.engine)["ledgrid/light/state"])
    assert light["state"] == "OFF"                    # the saved power is untouched
    rig.send("none")
    assert rig.show() is Showing.OFF and not any(map(any, rig.bulbs()))


def test_changes_made_during_a_session_show_afterwards(rig):
    rig.send("stretch")
    rig.engine.handle({"cmd": "mode", "mode": "clock"})
    assert rig.show() is Showing.SESSION
    rig.engine.handle({"cmd": "mode", "mode": "off"})
    assert rig.show() is Showing.SESSION
    rig.engine.handle({"cmd": "light", "state": "ON", "brightness": 40})
    rig.send("none")
    assert rig.show() is Showing.CLOCK and rig.grid.brightness == 40 / 255


def test_it_is_dropped_after_30_seconds_without_a_message(rig):
    rig.send("breathe")
    rig.wait(29.9)
    assert rig.show() is Showing.SESSION
    rig.send("breathe")                               # the repeat every 10 s keeps it
    rig.wait(29.9)
    assert rig.show() is Showing.SESSION
    assert rig.send("breathe", color="nonsense")      # a refused message does not
    rig.engine.changed = False
    rig.wait(0.1)
    assert rig.show() is Showing.EFFECT
    assert rig.engine.changed                         # so the Showing sensor follows
    rig.wait(1000)
    assert rig.show() is Showing.EFFECT


def test_a_change_of_the_wall_clock_does_not_drop_it(rig):
    rig.send("breathe")
    rig.wall.now += 3600
    assert rig.show() is Showing.SESSION


def test_nothing_of_it_is_saved_or_published_every_10_seconds(rig):
    rig.send("stretch")
    rig.show()
    rig.engine.changed = False
    before = rig.engine.snapshot()
    rig.send("stretch")
    rig.show()
    assert not rig.engine.changed and rig.engine.snapshot() == before
    other = Rig()                                     # a restart: nothing resumes
    other.engine.restore(json.loads(json.dumps(before)))
    assert other.show() is Showing.EFFECT


@pytest.mark.parametrize("fields", [
    {"phase": "dance"}, {"phase": None}, {"phase": ["stretch"]},
    {"ends_epoch": None}, {"ends_epoch": "soon"}, {"ends_epoch": float("nan")},
    {"ends_epoch": float("inf")}, {"paused": True, "seconds_left": None}, {"paused": "no"},
    {"progress": float("nan")}, {"started_epoch": float("inf")},
    {"color": None}, {"color": [1, 2]}, {"color": [float("nan"), 0, 0]},
    {"brightness": None}, {"brightness": float("inf")},
    {"phase": "breathe", "in_s": 0}, {"phase": "breathe", "out_s": -1},
    {"phase": "breathe", "in_s": None}, {"phase": "breathe", "in_s": float("nan")},
    {"phase": "end", "stats": None}, {"phase": "end", "stats": {"stretch": STATS["stretch"]}},
    {"phase": "end", "stats": {**STATS, "stretch": {"streak": 1, "week": [1], "month": 1}}},
])
def test_a_bad_message_is_refused_and_the_screen_stays(rig, fields):
    rig.send("quiet", left=100)
    rig.show()
    assert rig.send(**{"phase": "stretch", **fields})
    assert rig.show() is Showing.SESSION
    assert rig.engine.session.phase == "quiet" and rig.engine.session.seconds_left() == 100


# --- its clock ----------------------------------------------------------------

def test_the_grid_counts_by_itself_and_a_pause_stands_still(rig):
    session = rig.engine.session
    rig.send("stretch", left=20)
    rig.wait(5)
    assert session.seconds_left() == 15 and session.elapsed() == 5
    rig.send("stretch", left=15, paused=True, started_epoch=T0)
    rig.wait(8)
    rig.send("stretch", left=15, paused=True, started_epoch=T0 + 8)   # moved along or not: same
    assert session.seconds_left() == 15 and session.elapsed() == 5
    rig.send("stretch", left=15, started_epoch=T0 + 8)
    rig.wait(20)
    assert session.seconds_left() == 0 and session.elapsed() == 25


# --- text ---------------------------------------------------------------------

def test_the_font_has_every_letter_and_no_two_look_the_same():
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'?-"
    shapes = {}
    for ch in letters:
        rows = digits.FONT[ch]
        assert len(rows) == 5 and len({len(row) for row in rows}) == 1
        shapes.setdefault(tuple(rows), []).append(ch)
    # The old O is the 0, and the old S is the 5. Nothing new looks like anything else.
    assert sorted(v for v in shapes.values() if len(v) > 1) == [["O", "0"], ["S", "5"]]


def test_names_are_put_in_letters_the_font_has():
    assert digits.clean_text("Child\u2019s pose") == "CHILD'S POSE"
    assert digits.clean_text("  \u00c9tir\u00e9 (90/90) \U0001f9d8 ") == "ETIRE 90 90"
    assert digits.clean_text("\U0001f9d8") == ""


def test_a_long_name_slides_by_whole_and_a_short_one_stands_still(rig):
    def columns(text, t):
        rig.grid.clear()
        digits.scroll_text(rig.grid, text, 0, (255, 255, 255), t)
        return {x for x, _ in rig.lit()}

    assert columns("HIP", 0) == columns("HIP", 7.3)
    text = "HAMSTRING WITH TOWEL"
    travel = digits.text_width(text) + digits.SCROLL_GAP
    assert min(columns(text, 0)) == 0 and columns(text, 0) == columns(text, 0.9)
    period = digits.SCROLL_WAIT + travel / digits.SCROLL_SPEED
    assert columns(text, 0) == columns(text, period + 0.01)
    last = digits.SCROLL_WAIT + (digits.text_width(text) - COLS) / digits.SCROLL_SPEED + 0.01
    assert max(columns(text, last)) == COLS - 1       # its end comes into view
