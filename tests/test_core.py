import pytest

from ledgrid.config import load_config
from ledgrid.layout import COLS, NUM_PIXELS, ROWS, xy_to_index
from ledgrid.modes import Mode, ModeManager, Showing
from ledgrid.power import estimate_amps, limit_current


# --- layout ---------------------------------------------------------------

def test_corners():
    assert xy_to_index(0, ROWS - 1) == 0             # bottom-left is bulb 0
    assert xy_to_index(COLS - 1, ROWS - 1) == 14     # bottom row runs left to right
    assert xy_to_index(COLS - 1, ROWS - 2) == 15     # next row up runs right to left
    assert xy_to_index(0, 0) == NUM_PIXELS - 1       # top-left is bulb 149


def test_all_indices_unique():
    seen = {xy_to_index(x, y) for x in range(COLS) for y in range(ROWS)}
    assert seen == set(range(NUM_PIXELS))


# --- current limiter ------------------------------------------------------

WHITE = [(255, 255, 255)] * NUM_PIXELS


def test_full_white_estimate():
    assert estimate_amps(WHITE, 60, 0) == pytest.approx(9.0)
    assert estimate_amps(WHITE, 60, 1) == pytest.approx(9.15)


def test_frame_under_limit_is_untouched():
    frame = [(10, 20, 30)] * NUM_PIXELS
    out, scale = limit_current(frame, max_amps=5.0)
    assert out == frame and scale == 1.0


@pytest.mark.parametrize("max_amps", [0.5, 1.0, 2.0, 8.0])
def test_frame_over_limit_is_scaled_under_it(max_amps):
    out, scale = limit_current(WHITE, max_amps=max_amps)
    assert 0 < scale < 1
    assert estimate_amps(out) <= max_amps
    assert estimate_amps(out) > max_amps * 0.9       # and not dimmed more than needed


def test_colours_keep_their_ratio():
    out, _ = limit_current([(200, 100, 0)] * NUM_PIXELS, max_amps=1.0)
    r, g, b = out[0]
    assert b == 0 and r == pytest.approx(2 * g, abs=2)


def test_limit_below_idle_blanks_the_frame():
    out, scale = limit_current(WHITE, max_amps=0.1)   # idle alone is 0.15 A
    assert scale == 0.0 and set(out) == {(0, 0, 0)}


# --- mode priority --------------------------------------------------------

class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_priority_and_return_to_previous():
    m = ModeManager(FakeClock())
    m.set_mode(Mode.CLOCK)
    assert m.showing() is Showing.CLOCK
    m.timer_done = True
    assert m.showing() is Showing.TIMER_DONE
    m.alarm_ringing = True
    assert m.showing() is Showing.ALARM              # alarm beats a finished timer
    m.alarm_ringing = False
    assert m.showing() is Showing.TIMER_DONE
    m.timer_done = False
    assert m.showing() is Showing.CLOCK              # back to what was showing


def test_alerts_show_while_switched_off():
    m = ModeManager(FakeClock())
    m.power = False
    assert m.showing() is Showing.OFF
    m.alarm_ringing = True
    assert m.showing() is Showing.ALARM
    m.alarm_ringing = False
    assert m.showing() is Showing.OFF


def test_temporary_number_reverts():
    clock = FakeClock()
    m = ModeManager(clock)
    m.set_mode(Mode.EFFECT)
    m.show_number_for(10)
    assert m.showing() is Showing.NUMBER
    clock.now = 9.9
    assert m.showing() is Showing.NUMBER
    clock.now = 10.0
    assert m.showing() is Showing.EFFECT


def test_temporary_number_hidden_while_off_and_cleared_by_mode_change():
    m = ModeManager(FakeClock())
    m.show_number_for(10)
    m.power = False
    assert m.showing() is Showing.OFF
    m.power = True
    m.set_mode(Mode.CLOCK)
    assert m.showing() is Showing.CLOCK


# --- config ---------------------------------------------------------------

def test_config_loads_and_keeps_password_out_of_repr(tmp_path, monkeypatch):
    for key in ("MQTT_HOST", "MQTT_PORT", "MQTT_USERNAME", "MQTT_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    (tmp_path / "config.toml").write_text('max_amps = 2.5\nprimary_color = [1, 2, 3]\n')
    (tmp_path / ".env").write_text("MQTT_HOST=broker.test\nMQTT_PASSWORD=hunter2\n")
    cfg = load_config(tmp_path / "config.toml", tmp_path / ".env")
    assert cfg.max_amps == 2.5 and cfg.primary_color == (1, 2, 3)
    assert cfg.mqtt_host == "broker.test" and cfg.mqtt_port == 1883
    assert "hunter2" not in repr(cfg)


def test_config_rejects_bad_values(tmp_path):
    (tmp_path / "config.toml").write_text("max_brightness = 1.5\n")
    with pytest.raises(ValueError):
        load_config(tmp_path / "config.toml")
    (tmp_path / "config.toml").write_text("max_amp = 3\n")
    with pytest.raises(ValueError, match="unknown setting"):
        load_config(tmp_path / "config.toml")
