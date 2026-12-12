"""The grid follows the Smart Home Hub's alarms and timers; it sets none itself."""

import json
from datetime import datetime, timezone

import pytest

from ledgrid import mqtt
from ledgrid.config import Config
from ledgrid.engine import Engine
from ledgrid.grid import Grid, NullOutput
from ledgrid.hub import HubState
from ledgrid.layout import COLS, ROWS
from ledgrid.modes import Showing

T0 = 1_800_000_000.0     # an arbitrary "now"


class Clock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lit(grid):
    return {(x, y) for y in range(ROWS) for x in range(COLS) if any(grid.buf[y][x])}


@pytest.fixture
def wall():
    return Clock(T0)


@pytest.fixture
def engine(wall):
    return Engine(Config(), Grid(NullOutput()), mono=Clock(), wall=wall)


def show(engine, dt=0.025):
    engine.render(dt)
    return engine.showing


def start(engine, wall, alarm_id="alarm-1"):
    return engine.handle({"cmd": "hub_alarm_start", "data": {"alarm_id": alarm_id, "ts": iso(wall.now)}})


def timers(engine, wall, *items, ringing=False):
    return engine.handle({"cmd": "hub_timer", "data": {
        "timers": list(items), "ringing": ringing, "ts": iso(wall.now)}})


def running(wall, seconds, name=""):
    return {"id": name or "t", "name": name, "state": "running", "ends_epoch": wall.now + seconds}


# --- alarms -----------------------------------------------------------------

def test_alarm_shows_from_start_to_stop_and_returns(engine, wall):
    engine.handle({"cmd": "mode", "mode": "clock"})
    assert show(engine) is Showing.CLOCK
    assert start(engine, wall) is None
    assert show(engine) is Showing.ALARM and lit(engine.grid)
    wall.now += 90
    assert show(engine) is Showing.ALARM
    engine.handle({"cmd": "hub_alarm_stop", "data": {"alarm_id": "alarm-1", "reason": "user"}})
    assert show(engine) is Showing.CLOCK
    assert engine.mode_name == "clock"               # the user's mode was never touched


def test_alarm_shows_while_the_display_is_off(engine, wall):
    engine.handle({"cmd": "light", "state": "OFF"})
    start(engine, wall)
    assert show(engine) is Showing.ALARM
    engine.handle({"cmd": "hub_alarm_stop", "data": {}})
    assert show(engine) is Showing.OFF and not lit(engine.grid)


def test_stale_and_repeated_alarm_messages(engine, wall):
    old = {"cmd": "hub_alarm_start", "data": {"alarm_id": "a", "ts": iso(wall.now - 61)}}
    assert engine.handle(old) and show(engine) is not Showing.ALARM   # refused: over 60 s old
    start(engine, wall, "alarm-2")
    wall.now += 100
    start(engine, wall, "alarm-2")                    # delivered twice: the timeout is not reset
    wall.now += 35 * 60 - 99
    assert show(engine) is not Showing.ALARM
    start(engine, wall, "alarm-3")
    engine.handle({"cmd": "hub_alarm_stop", "data": {"alarm_id": "alarm-2"}})   # an earlier alarm
    assert show(engine) is Showing.ALARM


def test_alarm_gives_up_if_no_stop_arrives(engine, wall):
    start(engine, wall)
    wall.now += 35 * 60 - 1
    assert show(engine) is Showing.ALARM
    wall.now += 2
    assert show(engine) is not Showing.ALARM


def test_show_alarms_switch_and_alert_switch(engine, wall):
    engine.handle({"cmd": "show_alarms", "state": "OFF"})
    start(engine, wall)
    assert show(engine) is Showing.EFFECT
    engine.handle({"cmd": "alert", "state": "ON"})    # Home Assistant using the grid as an alert
    assert show(engine) is Showing.ALARM
    engine.handle({"cmd": "alert", "state": "OFF"})
    assert show(engine) is Showing.EFFECT
    assert engine.handle({"cmd": "alert", "state": "maybe"})


def test_schedule_is_kept(engine):
    engine.handle({"cmd": "hub_alarm_schedule", "data": {"alarms": ["07:00"], "next_epoch": T0 + 500}})
    assert engine.hub.next_alarm_epoch == T0 + 500
    engine.handle({"cmd": "hub_alarm_schedule", "data": {"alarms": [], "next_epoch": None}})
    assert engine.hub.next_alarm_epoch is None


# --- timers -----------------------------------------------------------------

def test_countdown_follows_the_hub_and_counts_by_itself(engine, wall):
    assert timers(engine, wall, running(wall, 300)) is None
    assert show(engine) is Showing.TIMER
    assert engine.hub.countdown() == ("running", 300)
    wall.now += 120                                   # no new message: the grid counts down
    assert engine.hub.countdown() == ("running", 180)
    timers(engine, wall)                              # cancelled at the hub
    assert show(engine) is Showing.EFFECT


def test_countdown_formats(engine, wall):
    def rows(seconds, t=0.1):
        timers(engine, wall, running(wall, seconds))
        engine._key = None                            # restart the frame's own clock
        engine.render(t)
        return {y for _, y in lit(engine.grid)}, len(lit(engine.grid))

    small = set(range(2, 7))
    assert rows(2 * 3600 + 5 * 60)[0] <= small        # H:MM in the small font
    assert rows(12 * 60 + 34)[0] <= small             # MM:SS
    assert rows(100)[0] <= small                      # 1:40
    assert rows(99)[0] == set(range(10))              # big seconds fill the height
    assert rows(42)[0] == set(range(10))
    lit_42 = rows(42)[1]
    assert rows(0.4)[1] > 0                           # "1"
    timers(engine, wall, running(wall, 8))            # last 10 s: it flashes
    levels = set()
    for _ in range(40):
        engine.render(0.025)
        levels.add(max(max(c) for row in engine.grid.buf for c in row) > 100)
    assert levels == {True, False}
    assert lit_42


def test_paused_timer_shows_frozen_and_dim(engine, wall):
    timers(engine, wall, {"id": "t", "name": "", "state": "paused", "seconds_left": 240})
    assert show(engine) is Showing.TIMER
    wall.now += 500
    assert engine.hub.countdown() == ("paused", 240)
    assert max(max(c) for row in engine.grid.buf for c in row) < 150


def test_several_timers_show_the_one_that_ends_first(engine, wall):
    timers(engine, wall, running(wall, 600, "pizza"), running(wall, 90, "tea"),
           {"id": "p", "name": "eggs", "state": "paused", "seconds_left": 5})
    assert engine.hub.countdown() == ("running", 90)
    wall.now += 95                                    # tea is over; pizza carries on
    assert engine.hub.countdown() == ("running", 505)


def test_timer_ring_shows_until_the_hub_stops_ringing(engine, wall):
    engine.handle({"cmd": "light", "state": "OFF"})
    timers(engine, wall, ringing=True)
    assert show(engine) is Showing.TIMER_DONE and lit(engine.grid)
    wall.now += 60
    timers(engine, wall, ringing=True)                # repeated: still ringing
    assert show(engine) is Showing.TIMER_DONE
    timers(engine, wall, ringing=False)
    assert show(engine) is Showing.OFF


def test_finished_countdown_waits_briefly_then_clears(engine, wall):
    timers(engine, wall, running(wall, 1))
    wall.now += 2                                     # ended; the ring message is on its way
    assert engine.hub.countdown() == ("running", 0)
    wall.now += 5                                     # it never came (retained stale state)
    assert engine.hub.countdown() is None and show(engine) is Showing.EFFECT


def test_priority(engine, wall):
    engine.handle({"cmd": "mode", "mode": "clock"})
    timers(engine, wall, running(wall, 500))
    assert show(engine) is Showing.TIMER              # a countdown beats the chosen mode
    engine.handle({"cmd": "number", "value": 7, "seconds": 10})
    assert show(engine) is Showing.NUMBER             # a pushed number beats the countdown
    timers(engine, wall, running(wall, 500), ringing=True)
    assert show(engine) is Showing.TIMER_DONE
    start(engine, wall)
    assert show(engine) is Showing.ALARM              # the alarm beats everything
    engine.handle({"cmd": "hub_alarm_stop", "data": {}})
    assert show(engine) is Showing.TIMER_DONE
    timers(engine, wall, running(wall, 500))
    assert show(engine) is Showing.NUMBER
    engine.handle({"cmd": "light", "state": "OFF"})
    assert show(engine) is Showing.OFF                # a countdown does not wake a dark display
    engine.handle({"cmd": "light", "state": "ON"})
    engine.handle({"cmd": "show_timers", "state": "OFF"})
    engine.modes._temp_number_until = None
    assert show(engine) is Showing.CLOCK


@pytest.mark.parametrize("data", [
    {"timers": [{"state": "running"}]},
    {"timers": [{"state": "exploded", "seconds_left": 1}]},
    {"timers": [{"state": "paused", "seconds_left": "soon"}]},
    {"timers": "none"},
])
def test_bad_timer_messages_are_refused(engine, data):
    assert engine.handle({"cmd": "hub_timer", "data": data})
    engine.render(0.025)


def test_hub_state_summary():
    wall = Clock(T0)
    hub = HubState(wall)
    assert hub.summary() == "idle"
    hub.timer_state({"timers": [{"state": "running", "ends_epoch": T0 + 9}]})
    assert hub.summary() == "timer running"
    hub.timer_state({"timers": [], "ringing": True})
    assert hub.summary() == "timer ringing"
    hub.alarm_start({"alarm_id": "x"})
    assert hub.summary() == "alarm ringing"


# --- the hub's MQTT messages --------------------------------------------------

def test_hub_topics_are_subscribed_and_parsed(engine, wall):
    cfg = engine.cfg
    for topic in ("hub/alarm/start", "hub/alarm/stop", "hub/alarm/schedule", "hub/timer/state"):
        assert topic in mqtt.command_topics(cfg)
    cmd = mqtt.parse_command(cfg, "hub/alarm/start", json.dumps({"alarm_id": "a", "ts": iso(T0)}))
    assert engine.handle(cmd) is None and show(engine) is Showing.ALARM
    state = mqtt.state_messages(cfg, engine)
    assert state["ledgrid/showing/state"] == "alarm" and state["ledgrid/hub/state"] == "alarm ringing"
    cmd = mqtt.parse_command(cfg, "hub/alarm/stop", '{"alarm_id": "a", "reason": "caught"}')
    assert engine.handle(cmd) is None and show(engine) is Showing.EFFECT
    cmd = mqtt.parse_command(cfg, "hub/timer/state", json.dumps(
        {"timers": [{"id": "1", "name": "tea", "state": "running", "ends_epoch": T0 + 60}],
         "ringing": False, "ts": iso(T0)}))
    assert engine.handle(cmd) is None and show(engine) is Showing.TIMER
    assert mqtt.parse_command(cfg, "hub/timer/state", "not json") is None
    assert mqtt.parse_command(cfg, "hub/timer/state", "[1]") is None


def test_showing_change_is_published_without_a_command(engine, wall):
    timers(engine, wall, running(wall, 5))
    engine.render(0.025)
    engine.changed = False
    wall.now += 20                                    # the countdown ran out by itself
    engine.render(0.025)
    assert engine.changed and engine.showing is Showing.EFFECT


# --- clock ----------------------------------------------------------------------

def test_clock_is_pacific_time_through_daylight_saving_changes(wall):
    engine = Engine(Config(), Grid(NullOutput()), wall=wall)

    def at(text):
        wall.now = datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()
        now = engine.now_fn()
        return now.hour, now.minute, now.second

    assert at("2027-01-15 20:30:00") == (12, 30, 0)      # winter: UTC-8
    assert at("2027-07-15 19:30:00") == (12, 30, 0)      # summer: UTC-7
    assert at("2027-03-14 09:59:59") == (1, 59, 59)      # spring forward: 1:59:59 PST ...
    assert at("2027-03-14 10:00:00") == (3, 0, 0)        # ... then 3:00:00 PDT
    assert at("2027-11-07 08:59:59") == (1, 59, 59)      # fall back: 1:59:59 PDT ...
    assert at("2027-11-07 09:00:00") == (1, 0, 0)        # ... then 1:00:00 PST again


def test_clock_options(engine):
    engine.handle({"cmd": "mode", "mode": "clock"})
    engine.render(0.025)
    inline = lit(engine.grid)
    assert engine.handle({"cmd": "clock_layout", "layout": "stacked"}) is None
    engine.render(0.025)
    assert lit(engine.grid) != inline
    assert engine.handle({"cmd": "clock_24h", "state": "ON"}) is None and engine.clock_24h
    assert engine.handle({"cmd": "clock_color", "color": "rainbow"}) is None
    engine.render(0.025)
    colours = {engine.grid.buf[y][x] for x, y in lit(engine.grid)}
    assert len(colours) > 4                               # rainbow digits
    assert engine.handle({"cmd": "clock_layout", "layout": "round"})
    other = Engine(engine.cfg, Grid(NullOutput()))
    other.restore(json.loads(json.dumps(engine.snapshot())))
    assert (other.clock_layout, other.clock_24h, other.clock_color) == ("stacked", True, "rainbow")
