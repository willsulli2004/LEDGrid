import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from ledgrid import digits, mqtt
from ledgrid.config import Config
from ledgrid.engine import SHUFFLE, Engine, effect_names
from ledgrid.palettes import PALETTES, sampler
from ledgrid.grid import Grid, NullOutput
from ledgrid.layout import COLS, NUM_PIXELS, ROWS
from ledgrid.modes import Mode, Showing
from ledgrid.patterns import REGISTRY, Context, create, names, pattern
from ledgrid.power import estimate_amps


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def lit(grid):
    return {(x, y) for y in range(ROWS) for x in range(COLS) if any(grid.buf[y][x])}


@pytest.fixture
def cfg():
    return Config()


@pytest.fixture
def engine(cfg):
    grid = Grid(NullOutput(), cfg.max_brightness, cfg.max_amps)
    noon = datetime(2026, 12, 12, 12, 34, 56, tzinfo=ZoneInfo("America/Los_Angeles"))
    return Engine(cfg, grid, now_fn=lambda: noon, mono=FakeClock())


# --- grid -----------------------------------------------------------------

def test_full_white_frame_respects_cap_and_current_limit():
    out = NullOutput()
    grid = Grid(out, max_brightness=0.5, max_amps=1.0)
    grid.fill((255, 255, 255))
    grid.show()
    assert len(out.frame) == NUM_PIXELS
    assert estimate_amps(out.frame) <= 1.0
    assert grid.limiter_scale < 1
    assert max(max(c) for c in out.frame) <= 127


def test_brightness_cap_holds_even_with_a_big_supply():
    out = NullOutput()
    grid = Grid(out, max_brightness=0.5, max_amps=100)
    grid.brightness = 5.0                       # nonsense value: still capped
    grid.fill((999, 999, 999))
    grid.show()
    assert set(out.frame) == {(127, 127, 127)}


def test_set_uses_the_serpentine_mapping():
    out = NullOutput()
    grid = Grid(out, max_brightness=1.0, max_amps=100)
    grid.set(0, 0, (255, 0, 0))                 # top-left = last bulb
    grid.set(0, ROWS - 1, (0, 255, 0))          # bottom-left = first bulb
    grid.set(99, 99, (255, 255, 255))           # off the grid: ignored
    grid.show()
    assert out.frame[149] == (255, 0, 0) and out.frame[0] == (0, 255, 0)
    assert sum(1 for c in out.frame if any(c)) == 2


# --- patterns -------------------------------------------------------------

def test_registry_has_the_original_eight_and_solid():
    assert {"rainbow", "plasma", "fire", "matrix", "ripples", "life", "sparkle", "comets",
            "solid"} <= set(names())
    assert REGISTRY["solid"].uses_color and not REGISTRY["fire"].uses_color


@pytest.mark.parametrize("name", names())
def test_every_pattern_runs_and_lights_something(name):
    grid = Grid(NullOutput())
    frame = create(name, Context((255, 120, 0)))
    seen = False
    for i in range(400):
        frame(grid, i / 40, 1 / 40)
        grid.show()
        seen = seen or bool(lit(grid))
    assert seen


def test_duplicate_pattern_names_are_refused():
    with pytest.raises(ValueError):
        pattern("fire", "again")(lambda ctx: None)


def test_solid_follows_the_colour_live(engine):
    engine.handle({"cmd": "light", "state": "ON", "effect": "solid", "color": {"r": 10, "g": 20, "b": 30}})
    engine.render(0.025)
    assert engine.grid.buf[0][0] == (10, 20, 30)
    engine.handle({"cmd": "light", "color": [200, 0, 0]})
    engine.render(0.025)
    assert engine.grid.buf[5][5] == (200, 0, 0)


# --- digits ---------------------------------------------------------------

def draw(n):
    grid = Grid(NullOutput())
    digits.number(digits.make_color((255, 255, 255)), n)(grid, 0, 0)
    return grid


def test_big_font_for_one_and_two_characters():
    assert {y for _, y in lit(draw(8))} == set(range(10))       # full height
    assert {y for _, y in lit(draw(42))} == set(range(10))
    xs = {x for x, _ in lit(draw(88))}
    assert xs == set(range(1, 7)) | set(range(8, 14))


def test_small_font_for_three_and_four_characters():
    for n in (123, 9999, -42, -999):
        assert {y for _, y in lit(draw(n))} <= set(range(2, 7))
    assert len(lit(draw(8888))) == 4 * 13


def test_negative_sign_is_drawn():
    assert (1, 4) in lit(draw(-5)) and (6, 5) in lit(draw(-5))  # big minus, left half
    assert (1, 4) not in lit(draw(5))


@pytest.mark.parametrize("bad", [10000, -1000, None, 10 ** 30])
def test_values_that_do_not_fit_show_the_error_pattern(bad):
    grid = draw(bad)
    colours = {grid.buf[y][x] for x, y in lit(grid)}
    assert lit(grid) and all(c[1] == 0 and c[2] == 0 for c in colours)   # red only


def test_clock_hours_and_minutes_contrast(engine):
    engine.handle({"cmd": "mode", "mode": "clock"})
    engine.render(0.025)
    buf = engine.grid.buf
    hour_colours = {buf[y][x] for y in range(2, 7) for x in range(0, 7) if any(buf[y][x])}
    minute_colours = {buf[y][x] for y in range(2, 7) for x in range(8, 15) if any(buf[y][x])}
    assert len(hour_colours) == 1 and len(minute_colours) == 1
    assert hour_colours != minute_colours


# --- engine ---------------------------------------------------------------

def test_light_commands(engine):
    assert engine.handle({"cmd": "light", "state": "ON", "brightness": 200,
                          "color": {"r": 1, "g": 2, "b": 3}, "effect": "fire"}) is None
    assert (engine.brightness, engine.color, engine.effect) == (200, (1, 2, 3), "fire")
    assert engine.modes.showing() is Showing.EFFECT
    engine.handle({"cmd": "light", "state": "OFF"})
    assert engine.mode_name == "off"
    engine.render(0.025)
    assert not lit(engine.grid)


def test_choosing_an_effect_leaves_clock_mode(engine):
    engine.handle({"cmd": "mode", "mode": "clock"})
    engine.handle({"cmd": "light", "state": "ON", "effect": "plasma"})
    assert engine.modes.mode is Mode.EFFECT


def test_mode_off_and_back_keeps_the_mode(engine):
    engine.handle({"cmd": "mode", "mode": "clock"})
    engine.handle({"cmd": "mode", "mode": "off"})
    assert engine.mode_name == "off"
    engine.handle({"cmd": "light", "state": "ON"})
    assert engine.mode_name == "clock"


@pytest.mark.parametrize("cmd", [
    {"cmd": "light", "effect": "no-such-effect", "brightness": 9},
    {"cmd": "light", "state": "MAYBE"},
    {"cmd": "light", "color": "red"},
    {"cmd": "light", "brightness": "bright"},
    {"cmd": "mode", "mode": "disco"},
    {"cmd": "number_seconds", "seconds": "soon"},
    {"cmd": "explode"},
    {},
])
def test_bad_commands_are_refused_and_change_nothing(engine, cmd):
    before = engine.snapshot()
    assert engine.handle(cmd)
    assert engine.snapshot() == before
    engine.render(0.025)


def test_number_stays_or_reverts(engine):
    clock = engine.modes._clock
    engine.handle({"cmd": "light", "state": "ON", "effect": "fire"})
    engine.handle({"cmd": "number", "value": "72", "seconds": 10})
    assert engine.number == 72 and engine.modes.showing() is Showing.NUMBER
    assert engine.mode_name == "effect"
    clock.now = 11
    assert engine.modes.showing() is Showing.EFFECT
    engine.handle({"cmd": "number", "value": 7.6})
    assert engine.number == 8 and engine.mode_name == "number"


def test_number_display_time_setting_is_used(engine):
    engine.handle({"cmd": "number_seconds", "seconds": "5"})
    engine.handle({"cmd": "number", "value": 3})
    assert engine.modes.showing() is Showing.NUMBER and engine.mode_name == "effect"
    engine.modes._clock.now = 6
    assert engine.modes.showing() is Showing.EFFECT


@pytest.mark.parametrize("value", ["abc", None, "nan", "inf", 123456])
def test_unshowable_number_draws_error_without_crashing(engine, value):
    assert engine.handle({"cmd": "number", "value": value}) is None
    engine.render(0.025)
    assert lit(engine.grid)


def test_alerts_draw_over_everything_and_release(engine):
    engine.handle({"cmd": "light", "state": "OFF"})
    engine.handle({"cmd": "alert", "state": "ON"})
    engine.render(0.3)
    assert lit(engine.grid) and engine.showing is Showing.ALARM
    engine.handle({"cmd": "alert", "state": "OFF"})
    engine.render(0.025)
    assert not lit(engine.grid)


def test_snapshot_round_trip_and_bad_snapshot(cfg, engine):
    engine.handle({"cmd": "light", "state": "ON", "brightness": 77, "color": [9, 8, 7],
                   "effect": "life"})
    engine.handle({"cmd": "mode", "mode": "clock"})
    other = Engine(cfg, Grid(NullOutput()))
    other.restore(json.loads(json.dumps(engine.snapshot())))
    assert other.snapshot() == engine.snapshot()
    other.restore({"brightness": "x", "mode": "nope", "effect": "gone"})
    other.render(0.025)


# --- MQTT -----------------------------------------------------------------

def test_discovery_lists_every_pattern_and_shares_one_device(cfg):
    found = mqtt.discovery(cfg, effect_names())
    light = found["homeassistant/light/ledgrid/light/config"]
    assert light["effect_list"] == ["shuffle"] + names() and light["schema"] == "json"
    assert light["supported_color_modes"] == ["rgb"]
    assert found["homeassistant/select/ledgrid/mode/config"]["options"] == [
        "effect", "clock", "number", "sports", "drawing", "off"]
    assert len({p["unique_id"] for p in found.values()}) == len(found) == 22
    for topic, payload in found.items():
        if "/palette/" in topic or "/saved_drawing/" in topic:
            key = topic.split("/")[-2]
            assert payload["availability_mode"] == "all" and payload["availability"] == [
                {"topic": "ledgrid/status"}, {"topic": f"ledgrid/{key}/available"}]
            continue
        assert payload["availability_topic"] == "ledgrid/status"
        assert payload["device"]["identifiers"] == ["ledgrid"]
        if "/sensor/" in topic:
            assert "command_topic" not in payload
        else:
            assert payload["command_topic"] in mqtt.command_topics(cfg)
        json.dumps(payload)


def test_state_messages(cfg, engine):
    engine.handle({"cmd": "light", "state": "ON", "brightness": 50, "color": [1, 2, 3],
                   "effect": "fire"})
    state = mqtt.state_messages(cfg, engine)
    assert json.loads(state["ledgrid/light/state"]) == {
        "state": "ON", "brightness": 50, "color_mode": "rgb",
        "color": {"r": 1, "g": 2, "b": 3}, "effect": "fire"}
    assert state["ledgrid/mode/state"] == "effect"
    engine.handle({"cmd": "light", "state": "OFF"})
    state = mqtt.state_messages(cfg, engine)
    assert json.loads(state["ledgrid/light/state"])["state"] == "OFF"
    assert state["ledgrid/mode/state"] == "off"


def test_commands_from_home_assistant_reach_the_engine(cfg, engine):
    for topic, payload in [
        ("ledgrid/light/set", '{"state": "ON", "effect": "comets", "brightness": 255}'),
        ("ledgrid/mode/set", "clock"),
        ("ledgrid/number_seconds/set", "0"),
        ("ledgrid/number/set", "21"),
        ("ledgrid/show_number", '{"value": -4, "seconds": 5}'),
    ]:
        assert engine.handle(mqtt.parse_command(cfg, topic, payload)) is None
    assert engine.effect == "comets" and engine.number == -4
    assert engine.mode_name == "number" and engine.modes.showing() is Showing.NUMBER


def test_effect_dropdown_picks_and_shows_the_effect(cfg, engine):
    engine.handle({"cmd": "mode", "mode": "clock"})
    engine.handle({"cmd": "light", "state": "OFF"})
    assert engine.handle(mqtt.parse_command(cfg, "ledgrid/effect/set", "tetris")) is None
    assert engine.effect == "tetris" and engine.mode_name == "effect"
    assert mqtt.state_messages(cfg, engine)["ledgrid/effect/state"] == "tetris"
    assert engine.handle(mqtt.parse_command(cfg, "ledgrid/effect/set", "nope"))


def test_palette_is_available_only_when_it_does_something(cfg, engine):
    def available():
        return mqtt.state_messages(cfg, engine)["ledgrid/palette/available"]
    engine.handle({"cmd": "light", "state": "ON", "effect": "flow"})
    assert available() == "online"
    engine.handle({"cmd": "light", "effect": "snake"})
    assert available() == "offline"
    engine.handle({"cmd": "light", "effect": "shuffle"})
    assert available() == "offline"                 # shuffle picks the palette itself
    engine.handle({"cmd": "mode", "mode": "clock"})
    assert available() == "offline"
    engine.handle({"cmd": "light", "effect": "sand"})
    engine.handle({"cmd": "light", "state": "OFF"})
    assert available() == "offline"


def test_junk_messages_are_ignored(cfg):
    assert mqtt.parse_command(cfg, "ledgrid/light/set", "{not json") is None
    assert mqtt.parse_command(cfg, "ledgrid/light/set", "[1, 2]") is None
    assert mqtt.parse_command(cfg, "other/topic", "x") is None


# --- part 2: library, palettes, speed, shuffle -------------------------------

def test_library_size_and_metadata():
    assert len(names()) >= 38                       # the brief asks for 30+
    for info in REGISTRY.values():
        assert info.description and info.name == info.name.lower()
    assert any(i.uses_palette for i in REGISTRY.values())


@pytest.mark.parametrize("name", list(PALETTES))
def test_palettes_wrap_and_stay_in_range(name):
    sample = sampler(name)
    for i in range(-20, 40):
        assert all(0 <= v <= 255 for v in sample(i / 13))
    assert sample(0.25) == pytest.approx(sample(1.25))


def test_palette_reaches_patterns_live(engine):
    engine.handle({"cmd": "light", "state": "ON", "effect": "flow"})
    engine.render(0.025)
    engine.handle({"cmd": "palette", "palette": "ocean"})
    engine.render(0.025)
    assert all(c[0] <= c[2] + 1 for row in engine.grid.buf for c in row)   # no reds in ocean
    assert engine.handle({"cmd": "palette", "palette": "mud"})


def test_speed_scales_effect_time_and_is_clamped(engine):
    engine.handle({"cmd": "light", "state": "ON", "effect": "rainbow"})
    engine.handle({"cmd": "speed", "speed": "2.0"})
    engine.render(1.0)
    assert engine._t == pytest.approx(2.0)
    engine.handle({"cmd": "speed", "speed": 99})
    assert engine.speed == 3.0
    assert engine.handle({"cmd": "speed", "speed": "fast"})
    assert engine.handle({"cmd": "speed", "speed": "nan"})


def test_shuffle_cycles_and_skips_excluded(cfg):
    cfg.shuffle_exclude = [n for n in names() if n not in ("fire", "plasma", "life")]
    engine = Engine(cfg, Grid(NullOutput()))
    assert engine.handle({"cmd": "light", "state": "ON", "effect": SHUFFLE}) is None
    engine.handle({"cmd": "shuffle_seconds", "seconds": 5})
    seen, last = [], None
    for _ in range(40):
        engine.render(1.0)
        if engine._shuffle_current != last:
            assert engine._shuffle_current != last
            last = engine._shuffle_current
            seen.append(last)
    assert set(seen) <= {"fire", "plasma", "life"} and len(seen) >= 6
    assert all(a != b for a, b in zip(seen, seen[1:]))          # never the same twice running
    assert engine.effect == SHUFFLE
    assert json.loads(mqtt.state_messages(cfg, engine)["ledgrid/light/state"])["effect"] == "shuffle"


def test_shuffle_also_shuffles_the_palette_and_keeps_the_users_choice(cfg):
    cfg.shuffle_exclude = [n for n in names() if n not in ("flow", "pulse", "spiral")]
    engine = Engine(cfg, Grid(NullOutput()))
    engine.handle({"cmd": "palette", "palette": "ocean"})
    engine.handle({"cmd": "light", "state": "ON", "effect": SHUFFLE})
    engine.handle({"cmd": "shuffle_seconds", "seconds": 5})
    used = set()
    for _ in range(600):
        engine.render(1.0)
        used.add(engine._palette_set)
    assert len(used) >= 6 and used <= set(PALETTES)
    assert engine.palette == "ocean"
    engine.handle({"cmd": "light", "effect": "flow"})
    engine.render(0.025)
    assert engine._palette_set == "ocean"


def test_new_settings_round_trip_and_reach_home_assistant(cfg, engine):
    for topic, payload in [("ledgrid/speed/set", "1.5"), ("ledgrid/palette/set", "party"),
                           ("ledgrid/shuffle_seconds/set", "60.0")]:
        assert engine.handle(mqtt.parse_command(cfg, topic, payload)) is None
    state = mqtt.state_messages(cfg, engine)
    assert (state["ledgrid/speed/state"], state["ledgrid/palette/state"],
            state["ledgrid/shuffle_seconds/state"]) == ("1.5", "party", "60")
    other = Engine(cfg, Grid(NullOutput()))
    other.restore(json.loads(json.dumps(engine.snapshot())))
    assert other.snapshot() == engine.snapshot()
