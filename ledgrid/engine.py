"""The display's state and what it draws each frame.

Commands arrive as dicts (from MQTT or the local CLI) through handle(). A bad
command is refused with a message; it never stops the display.
"""

import logging
import math
import random
import time
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from . import digits
from .color import parse_rgb
from .config import Config
from .drawings import Drawings
from .grid import Grid
from .hub import HubState
from .layout import COLS, NUM_PIXELS
from .modes import Mode, ModeManager, Showing
from .palettes import PALETTES, sampler
from .patterns import REGISTRY, Context, create, names
from .session import RESEND, TEST_SECONDS, Session
from .session_samples import sample as session_sample
from .session_screens import SessionScreen
from .sports import Game, State
from .sports.samples import sample
from .sports.scoreboard import DROP_COUNTDOWN, Scoreboard
from .sports.tracker import TEAMS, Tracker

log = logging.getLogger(__name__)

MAX_NUMBER_SECONDS = 3600
FINAL_MINUTES_MAX = 180
DROP_MINUTES_MAX = 30
DROP_LATE = 20 * 60                   # wait this long for a game that does not start
TEST_GAME_SECONDS = 120               # a pretend game ends by itself, so it cannot hide a real one
SHUFFLE = "shuffle"                  # the effect that cycles through the others
SPEED_MIN, SPEED_MAX = 0.2, 3.0
SHUFFLE_MIN, SHUFFLE_MAX = 5, 3600   # seconds per pattern
CLOCK_LAYOUTS = ["inline", "stacked"]
CLOCK_COLORS = ["light colour", "rainbow"]


def effect_names() -> list[str]:
    """What Home Assistant's effect list shows."""
    return [SHUFFLE] + names()


def _alarm_frame(g, t, dt):
    k = 0.5 + 0.5 * math.sin(t * 8)
    g.fill((255, 60 * k, 0) if int(t * 2) % 2 else (255 * k, 255 * k, 255 * k))


def _on_off(value) -> bool:
    text = str(value).upper()
    if text not in ("ON", "OFF"):
        raise ValueError(f"expected ON or OFF, not {value!r}")
    return text == "ON"


class Engine:
    def __init__(self, cfg: Config, grid: Grid,
                 now_fn: Callable[[], datetime] | None = None,
                 mono: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 saved: Drawings | None = None, sports: Tracker | None = None) -> None:
        self.cfg = cfg
        self.grid = grid
        self.saved = saved                         # the saved drawings
        self.sports = sports                       # follows the teams' games
        self.wall = wall
        self.tz = ZoneInfo(cfg.timezone)
        self.now_fn = now_fn or (lambda: datetime.fromtimestamp(wall(), self.tz))
        self.modes = ModeManager(mono)
        self.hub = HubState(wall, cfg.alarm_timeout_minutes * 60,
                            cfg.timer_ring_timeout_minutes * 60)
        self.session = Session(wall, mono)         # the stretch or meditation session
        self.mono = mono
        self._test_session: dict | None = None     # a pretend session, see _cmd_test_session
        self.clock_layout = cfg.clock_layout
        self.clock_24h = cfg.clock_24h
        self.clock_color = CLOCK_COLORS[0]         # also used by the timer countdown
        self.show_timers = True                    # follow the hub's timers
        self.show_alarms = True                    # follow the hub's alarms
        self.sports_auto = True                    # switch to the game when a team plays
        self.sports_final_minutes = 10.0           # keep the final score up this long
        self._dismissed: str | None = None         # a game the user switched away from
        self.sports_drop_minutes = 8.0             # the puck drops this long after the listed start
        self._test_game: Callable[[float], Game] | None = None
        self._test_until = 0.0
        self.alert = False                         # Home Assistant asked for the alarm animation
        self._showing = Showing.OFF
        self.game_summary = "no game"
        self.brightness = 128                      # 1..255, as Home Assistant sends it
        self.color = tuple(cfg.primary_color)
        self.effect = cfg.default_effect if cfg.default_effect in REGISTRY else next(iter(REGISTRY))
        self.number: int | None = 0                # None = a value that could not be read
        self.drawing = [(0, 0, 0)] * NUM_PIXELS    # row by row from the top-left
        self.number_seconds = 0.0                  # 0 = a number stays until the mode changes
        self.speed = 1.0                           # effects only
        self.palette = "rainbow"
        self.shuffle_seconds = 30.0
        unknown = [n for n in cfg.shuffle_exclude if n not in REGISTRY]
        if unknown:
            log.warning("shuffle_exclude names patterns that do not exist: %s", unknown)
        self._shuffle_current: str | None = None
        self._shuffle_left = 0.0
        self._shuffle_palette = "rainbow"          # shuffle picks its own; self.palette is kept
        self.changed = True                        # state to publish and save
        self._ctx = Context(self.color)
        self._palette_set = "rainbow"
        self._key = None
        self._frame = None
        self._t = 0.0

    # ---- commands ----------------------------------------------------------
    def handle(self, cmd: dict) -> str | None:
        """Apply one command. Returns None, or why it was refused."""
        try:
            handler = {
                "light": self._cmd_light,
                "mode": self._cmd_mode,
                "number": self._cmd_number,
                "drawing": self._cmd_drawing,
                "saved_drawing": self._cmd_saved_drawing,
                "number_seconds": self._cmd_number_seconds,
                "speed": self._cmd_speed,
                "palette": self._cmd_palette,
                "shuffle_seconds": self._cmd_shuffle_seconds,
                "clock_layout": self._cmd_clock_layout,
                "clock_24h": lambda c: setattr(self, "clock_24h", _on_off(c["state"])),
                "clock_color": self._cmd_clock_color,
                "show_timers": lambda c: setattr(self, "show_timers", _on_off(c["state"])),
                "show_alarms": lambda c: setattr(self, "show_alarms", _on_off(c["state"])),
                "sports_auto": lambda c: setattr(self, "sports_auto", _on_off(c["state"])),
                "sports_final_minutes": self._cmd_sports_final_minutes,
                "sports_team": self._cmd_sports_team,
                "sports_drop_minutes": self._cmd_sports_drop_minutes,
                "test_game": self._cmd_test_game,
                "alert": lambda c: setattr(self, "alert", _on_off(c["state"])),
                "hub_alarm_start": lambda c: self.hub.alarm_start(c["data"]),
                "hub_alarm_stop": lambda c: self.hub.alarm_stop(c["data"]),
                "hub_alarm_schedule": lambda c: self.hub.schedule(c["data"]),
                "session": self._cmd_session,
                "test_session": self._cmd_test_session,
                "hub_timer": lambda c: self.hub.timer_state(c["data"]),
            }.get(cmd.get("cmd"))
            if handler is None:
                raise ValueError(f"unknown command {cmd.get('cmd')!r}")
            handler(cmd)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as err:
            log.warning("refused command %r: %s", cmd, err)
            return str(err)
        if cmd["cmd"] != "session":                # repeated every 10 s, and nothing of it is saved
            self.changed = True
        return None

    def _choose(self, mode: Mode) -> None:
        """The user picked something to show: a game that is on makes way for it."""
        if self.modes.power and self._game_on():
            self._dismissed = self.game.id
        self.modes.set_mode(mode)

    def _cmd_light(self, cmd: dict) -> None:
        state = cmd.get("state")
        if state is not None and str(state).upper() not in ("ON", "OFF"):
            raise ValueError(f"state must be ON or OFF, not {state!r}")
        effect = cmd.get("effect")
        if effect is not None and effect not in REGISTRY and effect != SHUFFLE:
            raise ValueError(f"unknown effect {effect!r}")
        brightness = int(cmd["brightness"]) if "brightness" in cmd else None
        color = parse_rgb(cmd["color"]) if "color" in cmd else None
        # Everything is valid: apply it.
        if state is not None:
            self.modes.power = str(state).upper() == "ON"
        if brightness is not None:
            self.brightness = max(1, min(255, brightness))
        if color is not None:
            self.color = color
        if effect is not None:
            self.effect = effect
            self._choose(Mode.EFFECT)

    def _cmd_mode(self, cmd: dict) -> None:
        mode = str(cmd["mode"]).lower()
        if mode == "off":
            self.modes.power = False
            return
        if mode == "sports":
            self._dismissed = None                 # back to a game that was switched away from
            if not self._game_on():
                self.modes.set_mode(Mode.SPORTS)
        else:
            self._choose(Mode(mode))
        self.modes.power = True

    def _cmd_number(self, cmd: dict) -> None:
        try:
            self.number = int(round(float(cmd["value"])))
        except (ValueError, TypeError, OverflowError):
            self.number = None                     # shown as the error pattern
        seconds = float(cmd.get("seconds") or self.number_seconds)
        if seconds > 0:
            self.modes.show_number_for(min(seconds, MAX_NUMBER_SECONDS))
        else:
            self._choose(Mode.NUMBER)
            self.modes.power = True

    def _cmd_drawing(self, cmd: dict) -> None:
        self.drawing = self._parse_drawing(cmd["pixels"])
        self._choose(Mode.DRAWING)
        self.modes.power = True

    def _cmd_sports_team(self, cmd: dict) -> None:
        if cmd["team"] not in TEAMS:
            raise ValueError(f"unknown team {cmd['team']!r}")
        if self.sports is None:
            raise ValueError("sports_teams is empty in the config")
        self.sports.choose(TEAMS[cmd["team"]])
        self._dismissed = self._test_game = None       # picking a team means: show it

    def _cmd_sports_final_minutes(self, cmd: dict) -> None:
        minutes = float(cmd["minutes"])
        if minutes != minutes:
            raise ValueError("minutes is not a number")
        self.sports_final_minutes = max(0.0, min(minutes, FINAL_MINUTES_MAX))

    def _cmd_test_game(self, cmd: dict) -> None:
        kind, now = cmd["kind"], self.wall()
        self._test_game = None if kind == "off" else sample(kind, now)
        self._test_until = now + TEST_GAME_SECONDS

    def _cmd_session(self, cmd: dict) -> None:
        self.session.message(cmd["data"])
        self._test_session = None                  # a real session ends a pretend one

    def _cmd_test_session(self, cmd: dict) -> None:
        phase, paused, now = cmd["phase"], bool(cmd.get("paused")), self.wall()
        if phase == "off":
            if self._test_session is not None:     # it leaves a real session alone
                self._test_session = None
                self.session.clear()
            return
        if self.session.active() and self._test_session is None:
            raise ValueError("a real session is running")
        data = session_sample(phase, now, now, paused)
        self.session.clear()
        self.session.message(data)
        self._test_session = {"phase": phase, "paused": paused, "start": now, "began": now,
                              "sent": self.mono(), "until": self.mono() + TEST_SECONDS}

    def _repeat_test_session(self) -> None:
        """Send the pretend session's message again, as Home Assistant would."""
        test, steady = self._test_session, self.mono()
        if test is None:
            return
        if steady >= test["until"]:
            self._test_session = None
            self.session.clear()
            return
        data = session_sample(test["phase"], test["start"], self.wall(), test["paused"])
        if steady - test["sent"] >= RESEND or data["started_epoch"] != test["began"]:
            self.session.message(data)
            test["sent"], test["began"] = steady, data["started_epoch"]

    def _cmd_sports_drop_minutes(self, cmd: dict) -> None:
        minutes = float(cmd["minutes"])
        if minutes != minutes:
            raise ValueError("minutes is not a number")
        self.sports_drop_minutes = max(0.0, min(minutes, DROP_MINUTES_MAX))

    def _drop_delay(self) -> float:
        return self.sports_drop_minutes * 60

    def _cmd_saved_drawing(self, cmd: dict) -> None:
        found = self.saved.named(cmd["name"]) if self.saved else None
        if found is None:
            raise ValueError(f"no saved drawing is called {cmd['name']!r}")
        self._cmd_drawing(found)

    @staticmethod
    def _parse_drawing(pixels) -> list[tuple[int, int, int]]:
        if len(pixels) != NUM_PIXELS:
            raise ValueError(f"a drawing has {NUM_PIXELS} pixels, not {len(pixels)}")
        return [parse_rgb(p) for p in pixels]

    def _draw_drawing(self, g: Grid, t: float, dt: float) -> None:
        for i, c in enumerate(self.drawing):
            g.set(i % COLS, i // COLS, c)

    def _cmd_number_seconds(self, cmd: dict) -> None:
        self.number_seconds = max(0.0, min(float(cmd["seconds"]), MAX_NUMBER_SECONDS))

    def _cmd_speed(self, cmd: dict) -> None:
        speed = float(cmd["speed"])
        if speed != speed:
            raise ValueError("speed is not a number")
        self.speed = max(SPEED_MIN, min(speed, SPEED_MAX))

    def _cmd_palette(self, cmd: dict) -> None:
        if cmd["palette"] not in PALETTES:
            raise ValueError(f"unknown palette {cmd['palette']!r}")
        self.palette = cmd["palette"]

    def _cmd_shuffle_seconds(self, cmd: dict) -> None:
        seconds = float(cmd["seconds"])
        if seconds != seconds:
            raise ValueError("seconds is not a number")
        self.shuffle_seconds = max(SHUFFLE_MIN, min(seconds, SHUFFLE_MAX))
        self._shuffle_left = min(self._shuffle_left, self.shuffle_seconds)

    def _cmd_clock_layout(self, cmd: dict) -> None:
        if cmd["layout"] not in CLOCK_LAYOUTS:
            raise ValueError(f"unknown clock layout {cmd['layout']!r}")
        self.clock_layout = cmd["layout"]

    def _cmd_clock_color(self, cmd: dict) -> None:
        if cmd["color"] not in CLOCK_COLORS:
            raise ValueError(f"unknown clock colour {cmd['color']!r}")
        self.clock_color = cmd["color"]

    # ---- state -------------------------------------------------------------
    @property
    def showing(self) -> Showing:
        """What the last frame drew."""
        return self._showing

    @property
    def mode_name(self) -> str:
        if not self.modes.power:
            return "off"
        return "sports" if self.modes.game_on else self.modes.mode.value

    @property
    def game(self) -> Game | None:
        """The game the scoreboard is about: live, just finished or next."""
        if self._testing():
            return self._test_game(self.wall())
        return self.sports.current() if self.sports else None

    @property
    def sports_team(self) -> str | None:
        """The main team's name, as in the dropdown."""
        key = self.sports.main if self.sports else None
        return next((name for name, team in TEAMS.items() if team == key), None)

    def _testing(self) -> bool:
        return self._test_game is not None and self.wall() < self._test_until

    def _game_on(self) -> bool:
        """Whether a game takes over the display by itself."""
        game = self.game
        if game is None or game.id == self._dismissed:
            return False
        if self._testing():
            return True
        if not self.sports_auto:
            return False
        if game.state is State.FINAL:
            return (game.ended_at is not None
                    and self.wall() - game.ended_at < self.sports_final_minutes * 60)
        if game.state is State.NEXT:               # the countdown to the first puck drop
            past_drop = self.wall() - game.start - self._drop_delay()
            return -DROP_COUNTDOWN <= past_drop < DROP_LATE
        return True

    @property
    def palette_in_use(self) -> bool:
        """True when the palette setting changes what is on the display."""
        if self.mode_name != "effect":
            return False
        # Shuffle picks a palette itself, so the setting does nothing while it runs.
        return self.effect != SHUFFLE and REGISTRY[self.effect].uses_palette

    def _drawing_hex(self) -> list[str]:
        return ["#%02X%02X%02X" % c for c in self.drawing]

    @property
    def saved_name(self) -> str | None:
        """The saved drawing the display is set to, if it is one."""
        if self.mode_name != "drawing" or self.saved is None:
            return None
        return self.saved.name_of(self._drawing_hex())

    def snapshot(self) -> dict:
        return {
            "power": self.modes.power, "mode": self.modes.mode.value,
            "brightness": self.brightness, "color": list(self.color),
            "effect": self.effect, "number": self.number,
            "number_seconds": self.number_seconds,
            "drawing": self._drawing_hex(),
            "speed": self.speed, "palette": self.palette,
            "shuffle_seconds": self.shuffle_seconds,
            "clock_layout": self.clock_layout, "clock_24h": self.clock_24h,
            "clock_color": self.clock_color,
            "show_timers": self.show_timers, "show_alarms": self.show_alarms,
            "sports_auto": self.sports_auto,
            "sports_final_minutes": self.sports_final_minutes,
            "sports_drop_minutes": self.sports_drop_minutes,
            "sports_dismissed": self._dismissed,
            "sports_team": self.sports_team,
        }

    def restore(self, data: dict) -> None:
        """Take back a snapshot. Anything unreadable keeps its default."""
        try:
            self.modes.power = bool(data.get("power", True))
            self.modes.mode = Mode(data.get("mode", self.modes.mode.value))
            self.brightness = max(1, min(255, int(data.get("brightness", self.brightness))))
            self.color = parse_rgb(data.get("color", self.color))
            if data.get("effect") in REGISTRY or data.get("effect") == SHUFFLE:
                self.effect = data["effect"]
            if data.get("palette") in PALETTES:
                self.palette = data["palette"]
            number = data.get("number", self.number)
            self.number = number if digits.fits(number) else 0
            self.number_seconds = max(0.0, min(float(data.get("number_seconds", 0)),
                                               MAX_NUMBER_SECONDS))
            self.speed = max(SPEED_MIN, min(float(data.get("speed", 1.0)), SPEED_MAX))
            self.shuffle_seconds = max(SHUFFLE_MIN, min(
                float(data.get("shuffle_seconds", self.shuffle_seconds)), SHUFFLE_MAX))
            if data.get("clock_layout") in CLOCK_LAYOUTS:
                self.clock_layout = data["clock_layout"]
            if data.get("clock_color") in CLOCK_COLORS:
                self.clock_color = data["clock_color"]
            if "drawing" in data:
                self.drawing = self._parse_drawing(data["drawing"])
            self.clock_24h = bool(data.get("clock_24h", self.clock_24h))
            self.show_timers = bool(data.get("show_timers", True))
            self.show_alarms = bool(data.get("show_alarms", True))
            self.sports_auto = bool(data.get("sports_auto", True))
            self.sports_final_minutes = max(0.0, min(
                float(data.get("sports_final_minutes", self.sports_final_minutes)),
                FINAL_MINUTES_MAX))
            self.sports_drop_minutes = max(0.0, min(
                float(data.get("sports_drop_minutes", self.sports_drop_minutes)),
                DROP_MINUTES_MAX))
            self._dismissed = data.get("sports_dismissed")
            if self.sports and data.get("sports_team") in TEAMS:
                self.sports.choose(TEAMS[data["sports_team"]])
        except (ValueError, TypeError, KeyError) as err:
            log.warning("saved state was not fully readable: %s", err)
        self.changed = True

    # ---- drawing -----------------------------------------------------------
    def _digit_colors(self):
        """Colour for the first group of digits, and a contrasting one for the second."""
        spec = "rainbow" if self.clock_color == "rainbow" else self.color
        return digits.make_color(spec), digits.make_color(spec, 0.5)

    def _build(self, showing: Showing):
        if showing is Showing.EFFECT:
            name = self._shuffle_current if self.effect == SHUFFLE else self.effect
            return create(name, self._ctx)
        if showing is Showing.CLOCK:
            make = digits.clock_stacked if self.clock_layout == "stacked" else digits.clock
            return make(*self._digit_colors(), self.now_fn, self.clock_24h)
        if showing is Showing.TIMER:
            return digits.timer(*self._digit_colors(), self.hub.countdown)
        if showing is Showing.NUMBER:
            return digits.number(digits.make_color(self.color), self.number)
        if showing is Showing.SPORTS:
            return Scoreboard(lambda: self.game, self.wall, self.tz, lambda: self.clock_24h,
                              self._drop_delay)
        if showing is Showing.DRAWING:
            return self._draw_drawing
        if showing is Showing.SESSION:
            return SessionScreen(self.session)
        if showing is Showing.ALARM:
            return _alarm_frame
        if showing is Showing.TIMER_DONE:
            return digits.timer_done
        return lambda g, t, dt: g.clear()

    def _shuffle_step(self, dt: float) -> None:
        """Move shuffle on to another pattern when its time is up."""
        self._shuffle_left -= dt
        if self._shuffle_current is None or self._shuffle_left <= 0:
            allowed = [n for n in names() if n not in self.cfg.shuffle_exclude] or names()
            others = [n for n in allowed if n != self._shuffle_current] or allowed
            self._shuffle_current = random.choice(others)
            self._shuffle_left = self.shuffle_seconds
            if REGISTRY[self._shuffle_current].uses_palette:
                self._shuffle_palette = random.choice(list(PALETTES))

    def render(self, dt: float) -> None:
        self.modes.alarm_ringing = self.alert or (self.show_alarms and self.hub.alarm_ringing())
        self.modes.timer_done = self.show_timers and self.hub.timer_ringing()
        self.modes.timer_active = self.show_timers and self.hub.countdown() is not None
        self._repeat_test_session()
        self.modes.session_active = self.session.active()
        game = self.game
        game_on = self._game_on()
        summary = game.summary() if game else "no game"
        if game_on != self.modes.game_on or summary != self.game_summary:
            self.modes.game_on, self.game_summary = game_on, summary
            self.changed = True
        showing = self.modes.showing()
        if showing is not self._showing:
            self._showing = showing
            self.changed = True                    # Home Assistant's "Showing" sensor follows
        if showing is Showing.EFFECT:
            if self.effect == SHUFFLE:
                self._shuffle_step(dt)
            # a colour or palette change does not restart an effect
            key = (showing, self.effect, self._shuffle_current if self.effect == SHUFFLE else None)
        elif showing in (Showing.SPORTS, Showing.SESSION):
            key = (showing,)                       # these follow the game or the session
        else:
            key = (showing, self.color, self.number, self.clock_layout, self.clock_24h,
                   self.clock_color)
        if key != self._key:
            self._key = key
            self._t = 0.0
            self.grid.clear()
            self._frame = self._build(showing)
        self._ctx.color = self.color
        shuffling = showing is Showing.EFFECT and self.effect == SHUFFLE
        palette = self._shuffle_palette if shuffling else self.palette
        if palette != self._palette_set:
            self._palette_set = palette
            self._ctx.palette = sampler(palette)
        if showing is Showing.EFFECT:
            dt *= self.speed
        self._t += dt
        self._frame(self.grid, self._t, dt)
        alert = showing in (Showing.ALARM, Showing.TIMER_DONE)
        brightness = self.session.brightness if showing is Showing.SESSION else self.brightness
        self.grid.brightness = 1.0 if alert else brightness / 255
        self.grid.show()
