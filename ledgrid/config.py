"""Configuration: settings from config.toml, MQTT login from .env.

config.toml holds everything that is safe to read; .env holds the broker
address and login and is never committed. Environment variables win over .env.
"""

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

RGB = tuple[int, int, int]


@dataclass
class Config:
    # LEDs
    pin: str = "D18"
    fps: int = 40
    max_brightness: float = 0.5      # hard cap, 0..1; HA brightness scales under it
    max_amps: float = 1.0            # per-frame current limit
    ma_per_bulb: float = 60.0        # one bulb at full white
    idle_ma_per_bulb: float = 1.0
    # Look
    primary_color: RGB = (255, 120, 0)
    default_effect: str = "rainbow"
    shuffle_exclude: list[str] = field(default_factory=lambda: ["solid"])  # shuffle skips these
    timezone: str = "America/Los_Angeles"
    clock_layout: str = "inline"     # first-run default; then set in Home Assistant
    clock_24h: bool = False          # first-run default; then set in Home Assistant
    # The Smart Home Hub, whose alarms and timers the grid shows
    hub_topic_prefix: str = "hub"    # hub/alarm/start, hub/alarm/stop, hub/timer/state ...
    alarm_timeout_minutes: float = 35        # stop showing an alarm if no stop ever arrives
    timer_ring_timeout_minutes: float = 30   # the same for a finished timer
    # Teams whose games take over the display, most important first
    sports_teams: list[str] = field(default_factory=lambda: ["nhl:VGK"])
    # Daemon
    state_file: str = "state/state.json"   # relative to the folder the daemon runs in
    control_port: int = 8765         # the `ledgrid` commands reach the daemon here (this machine only)
    api_port: int = 8766             # HTTP API for drawn frames, this machine only; 0 = off
    # MQTT (topics only; the login comes from .env)
    device_id: str = "ledgrid"
    device_name: str = "LED Grid"
    discovery_prefix: str = "homeassistant"
    # Filled from .env
    mqtt_host: str = ""
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = field(default="", repr=False)

    def validate(self) -> None:
        if not 0 < self.max_brightness <= 1:
            raise ValueError("max_brightness must be above 0 and at most 1")
        if self.max_amps <= 0:
            raise ValueError("max_amps must be above 0")
        if not 1 <= self.fps <= 120:
            raise ValueError("fps must be between 1 and 120")
        if self.clock_layout not in ("inline", "stacked"):
            raise ValueError('clock_layout must be "inline" or "stacked"')
        from .sports.tracker import parse_team
        for team in self.sports_teams:
            parse_team(team)


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


def load_config(config_path: Path | None = None, env_path: Path | None = None) -> Config:
    cfg = Config()
    if config_path and config_path.exists():
        data = tomllib.loads(config_path.read_text(encoding="utf-8"))
        known = {f.name for f in fields(Config)} - {
            "mqtt_host", "mqtt_port", "mqtt_username", "mqtt_password"}
        for key, value in data.items():
            if key not in known:
                raise ValueError(f"unknown setting in {config_path.name}: {key}")
            if key == "primary_color":
                value = tuple(int(c) for c in value)
            setattr(cfg, key, value)
    env = read_env_file(env_path) if env_path else {}
    env.update({k: v for k, v in os.environ.items() if k.startswith("MQTT_")})
    cfg.mqtt_host = env.get("MQTT_HOST", "")
    cfg.mqtt_port = int(env.get("MQTT_PORT", "1883") or 1883)
    cfg.mqtt_username = env.get("MQTT_USERNAME", "")
    cfg.mqtt_password = env.get("MQTT_PASSWORD", "")
    cfg.validate()
    return cfg
