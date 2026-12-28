"""The stretch and meditation session: Home Assistant runs it, the grid draws it."""

import json
import threading
import urllib.request
from pathlib import Path

import pytest

from ledgrid import __version__, digits, mqtt
from ledgrid.api import FrameApi
from ledgrid.config import Config
from ledgrid.drawings import Drawings
from ledgrid.engine import Engine
from ledgrid.grid import Grid, NullOutput
from ledgrid.layout import COLS, ROWS, xy_to_index
from ledgrid.modes import Showing
from ledgrid.power import estimate_amps
from ledgrid.session import PHASES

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

    def burning(self, rows=range(ROWS)):
        """Where a bulb really gives light."""
        bulbs = self.bulbs()
        return {(x, y) for y in rows for x in range(COLS) if any(bulbs[xy_to_index(x, y)])}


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


@pytest.mark.parametrize("text", ["A", "HIP", "CAT COW", "HAMSTRING WITH TOWEL"])
def test_a_text_passes_by_one_column_at_a_time_without_a_stop(rig, text):
    def columns(step):
        rig.grid.clear()
        digits.scroll_text(rig.grid, text, 0, (255, 255, 255), (step + 0.5) / digits.SCROLL_SPEED)
        return [[any(rig.grid.buf[y][x]) for y in range(5)] for x in range(COLS)]

    travel = digits.text_width(text) + digits.SCROLL_GAP
    now = columns(0)
    assert not any(map(any, now))                     # it comes in from the right
    for step in range(1, COLS + 3 * travel):
        before, now = now, columns(step)
        assert now[:-1] == before[1:] and now != before
        if step > COLS:
            assert now == columns(step + travel)      # and round again
    assert columns(COLS)[0] == [row[0] == "1" for row in digits.FONT[text[0]]]


# --- the screens --------------------------------------------------------------

BLUE, RED = [60, 110, 255], [160, 0, 0]


def picture(rig, rows, columns=range(COLS)):
    """The lit bulbs as text, one line per row."""
    lit = rig.lit()
    return ["".join("#" if (x, y) in lit else "." for x in columns) for y in rows]


def written(text, rows=5):
    """How a text looks in the small font, for comparing with picture()."""
    return [".".join(digits.FONT[ch][r].replace("1", "#").replace("0", ".") for ch in text)
            for r in range(rows)]


def test_stretch_shows_the_name_and_the_seconds(rig):
    rig.send("stretch", left=42)
    rig.show()
    assert picture(rig, range(5, 10), range(4, 11)) == written("42")
    rig.show(COLS / digits.SCROLL_SPEED)              # the name has come in as far as the left edge
    assert picture(rig, range(0, 5), range(0, 11)) == written("CHI")
    rig.wait(33.5)
    rig.send("stretch", left=8.5)
    rig.show()
    assert picture(rig, range(5, 10), range(6, 9)) == written("9")      # rounded up


def test_above_99_seconds_it_shows_minutes_and_seconds(rig):
    def digits_of(left):
        rig.send("stretch", left=left)
        rig.show()
        rows = range(5, 10)
        return picture(rig, rows, range(1, 4)), picture(rig, rows, range(7, 14)), (5, 6) in rig.lit()

    assert digits_of(100) == (written("1"), written("40"), True)
    assert digits_of(125) == (written("2"), written("05"), True)
    assert digits_of(600) == (written("9"), written("59"), True)        # 10:00 has no room
    rig.send("stretch", left=99)
    rig.show()
    assert picture(rig, range(5, 10), range(4, 11)) == written("99")


def test_position_counts_in_a_dim_colour(rig):
    def brightest():
        return max(max(rig.grid.buf[y][x]) for y in range(5, 10) for x in range(1, 14))

    rig.send("position", left=10)
    rig.show()
    dim, shape = brightest(), picture(rig, range(5, 10), range(4, 11))
    rig.send("stretch", left=10)
    rig.show()
    assert dim < 0.5 * brightest() and shape == written("10")


@pytest.mark.parametrize("progress,rows", [(0, set()), (0.2, {9}), (0.5, {7, 8, 9}),
                                           (1, {5, 6, 7, 8, 9}), (7, {5, 6, 7, 8, 9})])
def test_progress_fills_the_outer_columns_from_the_bottom(rig, progress, rows):
    rig.send("ready", left=120, progress=progress, name="")
    rig.show()
    for x in (0, COLS - 1):
        assert {y for col, y in rig.lit() if col == x} == rows


def test_a_repeated_message_does_not_restart_the_name(rig):
    rig.send("position", name="Hamstring with towel")
    for _ in range(100):
        rig.show()
    before = picture(rig, range(5))
    rig.send("stretch", name="Hamstring with towel")
    rig.show(0)
    assert picture(rig, range(5)) == before
    rig.send("stretch", name="Hip flexor")            # another name comes in from the right
    rig.show(0)
    assert not any("#" in row for row in picture(rig, range(5)))
    rig.show(3 / digits.SCROLL_SPEED)
    assert picture(rig, range(5), range(COLS - 3, COLS)) == written("H")


@pytest.mark.parametrize("paused", [False, True])
@pytest.mark.parametrize("name", ["Hip", "Cat cow", "Hamstring with towel"])
def test_the_name_never_stands_still(rig, name, paused):
    """40 frames a second for 90 s, with the message sent again every 10 s."""
    frames, last, moved = 40, None, None
    for frame in range(90 * frames):
        if frame % (10 * frames) == 0:
            second = frame // frames
            phase = ("ready", "position", "stretch")[second // 30]
            rig.send(phase, name=name, left=120 - second, paused=paused, progress=second / 90)
        rig.show(1 / frames)
        rig.wait(1 / frames)
        assert rig.burning(range(5)) == {(x, y) for x, y in rig.lit() if y < 5}   # none of it dark
        now = picture(rig, range(5))
        if last is not None and now != last:
            assert [row[:-1] for row in now] == [row[1:] for row in last]     # one column on
            # 5 frames a column. Adding up the frame times may round one to 4 or 6.
            assert moved is None or 4 <= frame - moved <= 6
            moved = frame
        last = now
        assert frame - (moved or 0) <= 6


@pytest.mark.parametrize("phase", ["ready", "position", "stretch"])
@pytest.mark.parametrize("name", ["Hip", "Hamstring with towel"])
def test_a_pause_or_resume_does_not_restart_or_move_the_name(rig, name, phase):
    """Next to a session that is never paused, the name is in the same place in every frame."""
    steady, frames, seen = Rig(), 40, set()
    changes = {0: False, 130: True, 330: False, 415: True, 500: False}      # frame: paused
    for frame in range(700):
        if frame in changes:
            for each, paused in ((steady, False), (rig, changes[frame])):
                assert each.send(phase, name=name, left=60, paused=paused) is None
        for each in (steady, rig):
            each.show(1 / frames)
            each.wait(1 / frames)
        now = picture(rig, range(5))
        assert now == picture(steady, range(5)), f"frame {frame}"
        seen.add(tuple(now))
    assert len(seen) > COLS                           # it did move


def test_breathing_follows_in_and_out(rig):
    rig.send("breathe", color=BLUE, brightness=64)

    def light(at):
        rig.wait(T0 + at - rig.wall.now)
        rig.engine.session._heard = rig.mono.now
        rig.show()
        return sum(map(sum, rig.bulbs()))

    curve = [light(second / 2) for second in range(21)]
    assert curve[:9] == sorted(curve[:9]) and curve[0] * 5 < curve[8]          # 4 s in
    assert curve[8:] == sorted(curve[8:], reverse=True)                        # 6 s out
    assert curve[20] == curve[0] > 0
    held = light(23)
    rig.send("breathe", color=BLUE, brightness=64, paused=True, started_epoch=T0)
    shapes = set()
    for _ in range(5):                                # a pause holds the breath
        rig.wait(1)
        rig.show()
        shapes.add(frozenset(rig.lit()))
    assert len(shapes) == 1 and held


@pytest.mark.parametrize("phase", ["settle", "ending"])
def test_still_glow_does_not_move(rig, phase):
    rig.send(phase, color=BLUE, brightness=64)
    rig.show()
    first = rig.bulbs()
    rig.wait(7)
    rig.show()
    assert rig.bulbs() == first and any(map(any, first))


def test_ask_pulses_a_question_mark(rig):
    rig.send("ask")
    seen = set()
    for _ in range(100):
        rig.show()
        seen.add(max(map(max, rig.bulbs())))
        assert len(rig.lit()) == 4 * sum(row.count("1") for row in digits.FONT["?"])
    assert min(seen) > 0 and max(seen) > 3 * min(seen)


def test_quiet_shows_only_the_minutes_rounded_up(rig):
    for left, text in ((540, "9"), (481, "9"), (480, "8"), (1, "1"), (0, "0")):
        rig.send("quiet", left=left, color=RED, brightness=20)
        rig.show()
        assert picture(rig, range(2, 7), range(6, 9)) == written(text)
        assert len(rig.lit()) == "".join(written(text)).count("#")
        assert max(map(max, rig.bulbs())) == 3        # dim, but not dark


def test_the_end_shows_streaks_and_week_then_the_month(rig):
    rig.send("end")
    rig.show()
    assert picture(rig, range(5), range(0, 7)) == written("12")
    assert picture(rig, range(5), range(10, 13)) == written("9")
    left, right = rig.grid.buf[0][4], rig.grid.buf[0][10]
    assert left[0] > left[2] and right[2] > right[0]  # orange and blue
    done = [[rig.grid.buf[y][x] in (left, right) for x in range(1, 14, 2)] for y in (7, 9)]
    assert done == [[bool(d) for d in STATS[part]["week"]] for part in ("stretch", "meditation")]
    rig.wait(4.9)
    rig.show()
    assert picture(rig, range(5), range(0, 7)) == written("12")
    rig.send("end", started_epoch=T0)                 # a repeat does not start it over
    rig.wait(0.1)
    rig.show()
    assert picture(rig, range(2, 7), range(0, 7)) == written("18")
    assert picture(rig, range(2, 7), range(10, 13)) == written("7")
    assert picture(rig, [9]) == ["#" * COLS]


@pytest.mark.parametrize("stretch,meditation", [(100, 3), (5, 365), (1234, 1000)])
def test_streaks_of_100_or_more_show_one_after_the_other(rig, stretch, meditation):
    rig.send("end", stats={"stretch": {**STATS["stretch"], "streak": stretch},
                           "meditation": {**STATS["meditation"], "streak": meditation}})

    def number():
        rig.show()
        return [row.strip(".") for row in picture(rig, range(5))]

    def wanted(streak):
        return [row.strip(".") for row in written(str(min(streak, 999)))]

    assert number() == wanted(stretch)
    rig.wait(2.5)
    assert number() == wanted(meditation)
    rig.wait(2.5)
    rig.show()
    assert picture(rig, [9]) == ["#" * COLS]          # then the month as always


PHASE_LOOKS = [(p, [255, 120, 0], 128) for p in ("ready", "position", "stretch", "ask", "end")] + [
    ("settle", BLUE, 64), ("breathe", BLUE, 64), ("ending", BLUE, 64), ("quiet", RED, 20)]


@pytest.mark.parametrize("phase,color,brightness", PHASE_LOOKS)
def test_paused_is_dimmer_pulses_and_is_never_dark(rig, phase, color, brightness):
    look = {"color": color, "brightness": brightness, "name": "Hip"}
    rig.send(phase, **look)
    running = 0
    for _ in range(160):                              # 4 s, so that the name has come in
        rig.show()
        running = max(running, max(map(max, rig.bulbs())))
    # The name keeps moving: test_the_name_never_stands_still covers its rows.
    rows = range(5, ROWS) if phase in ("ready", "position", "stretch") else range(ROWS)
    shape = rig.burning(rows)
    rig.send(phase, paused=True, **look)
    peaks = set()
    for _ in range(160):                              # 4 s: more than one pulse
        rig.show()
        peaks.add(max(map(max, rig.bulbs())))
        if phase != "ask":                            # that one pulses by itself
            assert rig.burning(rows) == shape
    assert 0 < min(peaks) < max(peaks) < running or phase == "ask" and min(peaks) > 0


@pytest.mark.parametrize("phase", ["ready", "position", "stretch", "ask", "settle", "breathe",
                                   "quiet", "ending", "end"])
def test_the_power_limit_and_the_cap_hold_in_every_phase(rig, phase):
    rig.send(phase, color=[255, 255, 255], brightness=9999, started_epoch=T0 - 4)
    for _ in range(160):                              # 4 s: the name comes all the way in
        rig.show()
        assert estimate_amps(rig.bulbs()) <= rig.engine.cfg.max_amps + 1e-6
        assert max(map(max, rig.bulbs())) <= 127
    if phase == "breathe":
        assert rig.grid.limiter_scale < 1             # the limiter was really at work


def test_the_lights_own_brightness_is_back_after_the_session(rig):
    rig.engine.handle({"cmd": "light", "brightness": 200})
    rig.send("quiet", brightness=20)
    rig.show()
    assert rig.grid.brightness == 20 / 255
    rig.engine.handle({"cmd": "alert", "state": "ON"})
    rig.show()
    assert rig.grid.brightness == 1.0                 # an alarm stays bright
    rig.engine.handle({"cmd": "alert", "state": "OFF"})
    rig.send("none")
    rig.show()
    assert rig.grid.brightness == 200 / 255


# --- pretend sessions -----------------------------------------------------------

@pytest.mark.parametrize("paused", [False, True])
@pytest.mark.parametrize("phase", PHASES)
def test_a_pretend_session_repeats_itself_for_ten_minutes(rig, phase, paused):
    assert rig.engine.handle({"cmd": "test_session", "phase": phase, "paused": paused}) is None
    for _ in range(599):
        assert rig.show() is Showing.SESSION and any(map(any, rig.bulbs()))
        assert rig.engine.session.phase == phase and rig.engine.session.paused is paused
        rig.wait(1)
    rig.wait(1)
    assert rig.show() is Showing.EFFECT


def test_a_pretend_session_starts_over_and_can_be_switched_off(rig):
    rig.engine.handle({"cmd": "light", "state": "OFF"})
    rig.engine.handle({"cmd": "test_session", "phase": "position"})
    rig.wait(9)
    rig.show()
    assert rig.engine.session.seconds_left() == 1
    rig.wait(2)
    rig.show()
    assert rig.engine.session.seconds_left() == 9
    assert rig.engine.handle({"cmd": "test_session", "phase": "dance"})
    assert rig.show() is Showing.SESSION
    rig.engine.handle({"cmd": "test_session", "phase": "off"})
    assert rig.show() is Showing.OFF


def test_a_real_session_wins_over_a_pretend_one(rig):
    rig.engine.handle({"cmd": "test_session", "phase": "breathe"})
    rig.send("stretch")
    rig.wait(20)
    rig.show()
    assert rig.engine.session.phase == "stretch"
    assert rig.engine.handle({"cmd": "test_session", "phase": "breathe"})      # refused
    rig.engine.handle({"cmd": "test_session", "phase": "off"})                 # not its business
    assert rig.show() is Showing.SESSION
    rig.wait(10)
    assert rig.show() is Showing.EFFECT               # the 30 s drop still counts


# --- the frame API --------------------------------------------------------------

def test_the_frame_api_during_a_session(rig, tmp_path):
    api = FrameApi(0, Drawings(tmp_path / "drawings.json"))
    url = f"http://127.0.0.1:{api.port}/frame"
    pixels = ["#FF0000"] * 15 + ["#000000"] * 135

    def call(body=None):
        """One HTTP request, with the display loop run by hand until it is answered."""
        replies = []

        def ask():
            data = None if body is None else json.dumps(body).encode()
            with urllib.request.urlopen(url, data, timeout=5) as reply:
                replies.append((reply.status, json.loads(reply.read())))

        thread = threading.Thread(target=ask)
        thread.start()
        while thread.is_alive():
            api.apply(rig.engine)
            rig.show(0)
            api.answer(rig.engine)
            thread.join(0.005)
        return replies[0]

    try:
        rig.send("stretch")
        status, data = call()
        assert status == 200 and set(data) == {"pixels", "mode"} and data["mode"] == "session"
        assert data["pixels"] == rig.grid.hex_pixels() and len(set(data["pixels"])) > 1
        assert call({"pixels": pixels}) == (200, {"ok": True, "covered_by": "session"})
        assert call()[1]["mode"] == "session"
        rig.send("none")
        assert call() == (200, {"pixels": pixels, "mode": "drawing"})
    finally:
        api.stop()


def test_the_version_is_the_same_everywhere():
    text = (Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{__version__}"' in text
