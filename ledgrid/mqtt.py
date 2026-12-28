"""Home Assistant over MQTT: discovery, state and commands.

Topics (with the default device_id "ledgrid"):
    ledgrid/status                 online / offline (retained, last will)
    ledgrid/light/state  + /set    JSON light: state, brightness, color, effect
    ledgrid/mode/state   + /set    effect / clock / number / sports / drawing / off
    ledgrid/effect/state + /set    the effect, as a dropdown (same list as the light's)
    ledgrid/number/state + /set    the number to show
    ledgrid/number_seconds/state + /set   how long a number shows (0 = until changed)
    ledgrid/show_number            JSON {"value": 72, "seconds": 10}, for automations
    ledgrid/speed/state  + /set    effect speed, 0.2 to 3
    ledgrid/palette/available      online only while the current effect uses the palette
    ledgrid/palette/state + /set   the palette for effects that use one
    ledgrid/shuffle_seconds/state + /set  seconds per pattern in the shuffle effect

    ledgrid/clock_layout, clock_24h, clock_color, show_timers, show_alarms, alert
                                   (each with /state + /set)
    ledgrid/saved_drawing/state + /set    the saved drawing on the display, by name
    ledgrid/saved_drawing/available       online only while there are saved drawings
    ledgrid/sports_auto, sports_final_minutes, sports_drop_minutes   (each with /state + /set)
    ledgrid/sports_team/state + /set    the team to follow, by name
    ledgrid/game/state             the team's game in one line
    ledgrid/showing/state          what is on the display right now
    ledgrid/hub/state              what the grid believes the hub is doing

    ledgrid/session/set            JSON, the whole picture of a stretch or meditation
                                   session, for automations (see session.py)

It also listens to the Smart Home Hub (see hub.py): hub/alarm/start,
hub/alarm/stop, hub/alarm/schedule and hub/timer/state.

The functions at the top are plain data in, data out, so they are tested
without a broker. Bridge is the only part that talks to one.
"""

import json
import logging
import threading
from typing import Callable

from .config import Config
from .digits import NUMBER_MAX, NUMBER_MIN
from .engine import (CLOCK_COLORS, CLOCK_LAYOUTS, DROP_MINUTES_MAX, FINAL_MINUTES_MAX,
                     MAX_NUMBER_SECONDS, SHUFFLE_MAX, SHUFFLE_MIN,
                     SPEED_MAX, SPEED_MIN, Engine)
from .palettes import PALETTES
from .sports.tracker import TEAMS

log = logging.getLogger(__name__)

MODES = ["effect", "clock", "number", "sports", "drawing", "off"]
HA_STATUS_TOPIC = "homeassistant/status"
NO_DRAWINGS = "No saved drawings"     # the dropdown needs an option even when greyed out


def status_topic(cfg: Config) -> str:
    return f"{cfg.device_id}/status"


def saved_drawing_topic(cfg: Config) -> str:
    return f"{cfg.discovery_prefix}/select/{cfg.device_id}/saved_drawing/config"


def discovery(cfg: Config, effects: list[str], drawings: list[str] = ()) -> dict[str, dict]:
    """Discovery topic -> config payload, one per entity."""
    base = cfg.device_id
    device = {
        "identifiers": [cfg.device_id],
        "name": cfg.device_name,
        "manufacturer": "DIY",
        "model": "15x10 WS2811 grid (Raspberry Pi 5)",
    }

    def entity(component: str, key: str, **payload) -> tuple[str, dict]:
        payload.update({
            "unique_id": f"{cfg.device_id}_{key}",
            "state_topic": f"{base}/{key}/state",
            "availability_topic": status_topic(cfg),
            "device": device,
        })
        if component != "sensor":
            payload["command_topic"] = f"{base}/{key}/set"
        return f"{cfg.discovery_prefix}/{component}/{cfg.device_id}/{key}/config", payload

    found = dict([
        entity("light", "light", name=None, schema="json", brightness=True,
               supported_color_modes=["rgb"], effect=True, effect_list=effects,
               icon="mdi:led-strip-variant"),
        entity("select", "mode", name="Mode", options=MODES, icon="mdi:view-grid"),
        entity("select", "effect", name="Effect", options=effects, icon="mdi:creation"),
        entity("number", "number", name="Number", min=NUMBER_MIN, max=NUMBER_MAX, step=1,
               mode="box", icon="mdi:numeric"),
        entity("number", "number_seconds", name="Number display time", min=0,
               max=MAX_NUMBER_SECONDS, step=1, mode="box", unit_of_measurement="s",
               entity_category="config", icon="mdi:timer-outline"),
        entity("number", "speed", name="Effect speed", min=SPEED_MIN, max=SPEED_MAX, step=0.1,
               mode="slider", icon="mdi:speedometer"),
        entity("select", "palette", name="Palette", options=list(PALETTES), icon="mdi:palette"),
        entity("select", "saved_drawing", name="Saved drawing",
               options=list(drawings) or [NO_DRAWINGS], icon="mdi:image-multiple"),
        entity("number", "shuffle_seconds", name="Shuffle interval", min=SHUFFLE_MIN,
               max=SHUFFLE_MAX, step=5, mode="box", unit_of_measurement="s",
               entity_category="config", icon="mdi:shuffle-variant"),
        entity("select", "clock_layout", name="Clock layout", options=CLOCK_LAYOUTS,
               icon="mdi:clock-digital"),
        entity("switch", "clock_24h", name="Clock 24-hour", icon="mdi:hours-24"),
        entity("select", "clock_color", name="Clock colour", options=CLOCK_COLORS,
               icon="mdi:palette-outline"),
        entity("switch", "show_timers", name="Show hub timers", icon="mdi:timer-sand",
               entity_category="config"),
        entity("switch", "show_alarms", name="Show hub alarms", icon="mdi:alarm",
               entity_category="config"),
        entity("select", "sports_team", name="Team", options=list(TEAMS),
               icon="mdi:hockey-sticks"),
        entity("switch", "sports_auto", name="Auto sports mode", icon="mdi:hockey-puck"),
        entity("number", "sports_final_minutes", name="Final score display time", min=0,
               max=FINAL_MINUTES_MAX, step=1, mode="box", unit_of_measurement="min",
               entity_category="config", icon="mdi:scoreboard-outline"),
        entity("number", "sports_drop_minutes", name="Puck drop after start time", min=0,
               max=DROP_MINUTES_MAX, step=1, mode="box", unit_of_measurement="min",
               entity_category="config", icon="mdi:timer-play-outline"),
        entity("sensor", "game", name="Game", icon="mdi:scoreboard"),
        entity("switch", "alert", name="Alert", icon="mdi:alarm-light"),
        entity("sensor", "showing", name="Showing", icon="mdi:monitor-eye",
               entity_category="diagnostic"),
        entity("sensor", "hub", name="Hub status", icon="mdi:home-sound-in",
               entity_category="diagnostic"),
    ])
    # Greyed out: the palette unless the current effect uses it, and the saved
    # drawings while there are none.
    for key in ("palette", "saved_drawing"):
        select = found[f"{cfg.discovery_prefix}/select/{cfg.device_id}/{key}/config"]
        del select["availability_topic"]
        select["availability"] = [{"topic": status_topic(cfg)}, {"topic": f"{base}/{key}/available"}]
        select["availability_mode"] = "all"
    return found


def state_messages(cfg: Config, engine: Engine) -> dict[str, str]:
    """State topic -> payload for everything Home Assistant shows."""
    base = cfg.device_id
    r, g, b = engine.color
    messages = {
        f"{base}/light/state": json.dumps({
            "state": "ON" if engine.modes.power else "OFF",
            "brightness": engine.brightness,
            "color_mode": "rgb",
            "color": {"r": r, "g": g, "b": b},
            "effect": engine.effect,
        }),
        f"{base}/mode/state": engine.mode_name,
        f"{base}/effect/state": engine.effect,
        f"{base}/number_seconds/state": str(int(engine.number_seconds)),
        f"{base}/speed/state": f"{engine.speed:.1f}",
        f"{base}/palette/state": engine.palette,
        f"{base}/palette/available": "online" if engine.palette_in_use else "offline",
        # "None" is how an MQTT select is told that no option is chosen.
        f"{base}/saved_drawing/state": engine.saved_name or "None",
        f"{base}/saved_drawing/available":
            "online" if engine.saved and engine.saved.all() else "offline",
        f"{base}/shuffle_seconds/state": str(int(engine.shuffle_seconds)),
        f"{base}/clock_layout/state": engine.clock_layout,
        f"{base}/clock_24h/state": "ON" if engine.clock_24h else "OFF",
        f"{base}/clock_color/state": engine.clock_color,
        f"{base}/show_timers/state": "ON" if engine.show_timers else "OFF",
        f"{base}/show_alarms/state": "ON" if engine.show_alarms else "OFF",
        f"{base}/sports_team/state": engine.sports_team or "None",
        f"{base}/sports_auto/state": "ON" if engine.sports_auto else "OFF",
        f"{base}/sports_final_minutes/state": str(int(engine.sports_final_minutes)),
        f"{base}/sports_drop_minutes/state": str(int(engine.sports_drop_minutes)),
        f"{base}/game/state": engine.game_summary,
        f"{base}/alert/state": "ON" if engine.alert else "OFF",
        f"{base}/showing/state": engine.showing.value,
        f"{base}/hub/state": engine.hub.summary(),
    }
    if engine.number is not None and NUMBER_MIN <= engine.number <= NUMBER_MAX:
        messages[f"{base}/number/state"] = str(engine.number)
    return messages


SWITCHES = ("clock_24h", "show_timers", "show_alarms", "sports_auto", "alert")
HUB_TOPICS = {                     # topic under hub_topic_prefix -> command
    "alarm/start": "hub_alarm_start",
    "alarm/stop": "hub_alarm_stop",
    "alarm/schedule": "hub_alarm_schedule",
    "timer/state": "hub_timer",
}


def command_topics(cfg: Config) -> list[str]:
    base = cfg.device_id
    keys = ("light", "mode", "effect", "number", "number_seconds", "speed", "palette",
            "saved_drawing", "shuffle_seconds", "clock_layout", "clock_color",
            "sports_team", "sports_final_minutes", "sports_drop_minutes") + SWITCHES
    return ([f"{base}/{key}/set" for key in keys] + [f"{base}/show_number", f"{base}/session/set"]
            + [f"{cfg.hub_topic_prefix}/{name}" for name in HUB_TOPICS])


def parse_command(cfg: Config, topic: str, payload: str) -> dict | None:
    """Turn an MQTT message into a command for the engine, or None if it is not one."""
    base = cfg.device_id
    try:
        if topic == f"{base}/light/set":
            data = json.loads(payload)
            return {**data, "cmd": "light"} if isinstance(data, dict) else None
        if topic == f"{base}/mode/set":
            return {"cmd": "mode", "mode": payload}
        if topic == f"{base}/effect/set":            # picking an effect also shows it
            return {"cmd": "light", "state": "ON", "effect": payload}
        if topic == f"{base}/number/set":
            return {"cmd": "number", "value": payload}
        if topic == f"{base}/number_seconds/set":
            return {"cmd": "number_seconds", "seconds": payload}
        if topic == f"{base}/speed/set":
            return {"cmd": "speed", "speed": payload}
        if topic == f"{base}/palette/set":
            return {"cmd": "palette", "palette": payload}
        if topic == f"{base}/saved_drawing/set":
            return {"cmd": "saved_drawing", "name": payload}
        if topic == f"{base}/shuffle_seconds/set":
            return {"cmd": "shuffle_seconds", "seconds": payload}
        if topic == f"{base}/sports_final_minutes/set":
            return {"cmd": "sports_final_minutes", "minutes": payload}
        if topic == f"{base}/sports_drop_minutes/set":
            return {"cmd": "sports_drop_minutes", "minutes": payload}
        if topic == f"{base}/sports_team/set":
            return {"cmd": "sports_team", "team": payload}
        if topic == f"{base}/clock_layout/set":
            return {"cmd": "clock_layout", "layout": payload}
        if topic == f"{base}/clock_color/set":
            return {"cmd": "clock_color", "color": payload}
        for key in SWITCHES:
            if topic == f"{base}/{key}/set":
                return {"cmd": key, "state": payload}
        for name, cmd in HUB_TOPICS.items():
            if topic == f"{cfg.hub_topic_prefix}/{name}":
                data = json.loads(payload)
                return {"cmd": cmd, "data": data} if isinstance(data, dict) else None
        if topic == f"{base}/session/set":
            data = json.loads(payload)
            return {"cmd": "session", "data": data} if isinstance(data, dict) else None
        if topic == f"{base}/show_number":
            data = json.loads(payload)
            if not isinstance(data, dict):
                data = {"value": data}
            return {"cmd": "number", "value": data.get("value"), "seconds": data.get("seconds")}
    except json.JSONDecodeError:
        log.warning("ignored a message on %s that was not valid JSON", topic)
    return None


class Bridge:
    """The connection to the broker. Commands go to `on_command` from paho's thread."""

    def __init__(self, cfg: Config, effects: list[str], on_command: Callable[[dict], None],
                 drawings: Callable[[], list[str]] = list) -> None:
        import paho.mqtt.client as mqtt

        self.cfg = cfg
        self.effects = effects
        self.drawings = drawings             # gives the names for the dropdown
        self.on_command = on_command
        self._needs_state = threading.Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.device_id)
        if cfg.mqtt_username:
            self.client.username_pw_set(cfg.mqtt_username, cfg.mqtt_password)
        self.client.will_set(status_topic(cfg), "offline", qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def start(self) -> None:
        # Asynchronous: the display runs even while the broker is unreachable,
        # and paho keeps retrying in its own thread.
        self.client.connect_async(self.cfg.mqtt_host, self.cfg.mqtt_port, keepalive=30)
        self.client.loop_start()

    def stop(self) -> None:
        if self.client.is_connected():
            self.client.publish(status_topic(self.cfg), "offline", qos=1,
                                retain=True).wait_for_publish(2)
        self.client.disconnect()
        self.client.loop_stop()

    def take_needs_state(self) -> bool:
        """True once after each (re)connect or Home Assistant restart."""
        if self._needs_state.is_set():
            self._needs_state.clear()
            return True
        return False

    def publish_state(self, engine: Engine) -> None:
        if not self.client.is_connected():
            return
        for topic, payload in state_messages(self.cfg, engine).items():
            self.client.publish(topic, payload, qos=1, retain=True)

    def announce_drawings(self) -> None:
        """Send the dropdown again with the current names."""
        if self.client.is_connected():
            topic = saved_drawing_topic(self.cfg)
            payload = discovery(self.cfg, self.effects, self.drawings())[topic]
            self.client.publish(topic, json.dumps(payload), qos=1, retain=True)

    def _announce(self) -> None:
        for topic, payload in discovery(self.cfg, self.effects, self.drawings()).items():
            self.client.publish(topic, json.dumps(payload), qos=1, retain=True)
        self.client.publish(status_topic(self.cfg), "online", qos=1, retain=True)
        self._needs_state.set()

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            log.error("the broker refused the connection: %s", reason_code)
            return
        log.info("connected to the MQTT broker")
        for topic in command_topics(self.cfg) + [HA_STATUS_TOPIC]:
            client.subscribe(topic, qos=1)
        self._announce()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        log.warning("disconnected from the MQTT broker (%s); retrying", reason_code)

    def _on_message(self, client, userdata, message) -> None:
        payload = message.payload.decode("utf-8", errors="replace")
        if message.topic == HA_STATUS_TOPIC:
            if payload == "online":            # Home Assistant restarted: announce again
                self._announce()
            return
        cmd = parse_command(self.cfg, message.topic, payload)
        if cmd is not None:
            self.on_command(cmd)
