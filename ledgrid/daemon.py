"""The long-running process that owns the LEDs.

One fixed-rate loop: take commands (from MQTT, the local `ledgrid`
commands and the frame API), publish and save state when it changed, draw a frame, sleep.
"""

import json
import logging
import queue
import signal
import socket
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from . import __version__
from .api import open_api
from .config import Config
from .drawings import Drawings
from .engine import Engine, effect_names
from .grid import Grid, NeoPixelOutput, NullOutput, SimOutput
from .sports.tracker import Tracker

log = logging.getLogger(__name__)

SAVE_INTERVAL = 2.0      # seconds between writes of the state file, at most
SETTLE_SECONDS = 1.0     # for Home Assistant to take in a changed dropdown list
STATS_INTERVAL = 60.0    # seconds between frame-time log lines


def load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as err:
        log.warning("could not read %s: %s", path, err)
        return {}


def save_state(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)                # the old file stays whole if power is lost mid-write
    except OSError as err:
        log.warning("could not save %s: %s", path, err)


def open_control_socket(port: int) -> socket.socket | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError as err:
        log.warning("local commands are off: port %d is not free (%s)", port, err)
        sock.close()
        return None
    sock.setblocking(False)
    return sock


def drain_control_socket(sock: socket.socket, engine: Engine) -> None:
    while True:
        try:
            data, sender = sock.recvfrom(4096)
        except (BlockingIOError, ConnectionError):
            return
        try:
            cmd = json.loads(data)
            error = engine.handle(cmd) if isinstance(cmd, dict) else "not a command"
        except json.JSONDecodeError:
            error = "not valid JSON"
        try:
            sock.sendto((error or "ok").encode(), sender)
        except OSError:
            pass


def run(cfg: Config, sim: bool = False, use_mqtt: bool = True, headless: bool = False,
        seconds: float | None = None) -> None:
    log.info("ledgrid %s", __version__)
    output = NullOutput() if headless else SimOutput() if sim else NeoPixelOutput(cfg.pin)
    grid = Grid(output, cfg.max_brightness, cfg.max_amps, cfg.ma_per_bulb, cfg.idle_ma_per_bulb)
    state_path = Path(cfg.state_file)
    drawings = Drawings(state_path.with_name("drawings.json"))
    sports = Tracker(cfg.sports_teams) if cfg.sports_teams else None
    engine = Engine(cfg, grid, saved=drawings, sports=sports)
    engine.restore(load_state(state_path))

    commands: queue.Queue[dict] = queue.Queue()
    bridge = None
    if use_mqtt and cfg.mqtt_host:
        from .mqtt import Bridge
        bridge = Bridge(cfg, effect_names(), commands.put, drawings.names)
        bridge.start()
    elif use_mqtt:
        log.warning("MQTT_HOST is not set: running without Home Assistant")
    control = open_control_socket(cfg.control_port)
    api = open_api(cfg.api_port, drawings)

    if sports:
        sports.start()

    stopping = False

    def stop(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    period = 1.0 / cfg.fps
    start = last = time.monotonic()
    last_save = 0.0
    drawings_seen = drawings.version
    republish_at: float | None = None
    saver = ThreadPoolExecutor(1, "save")    # a slow SD card must not freeze the display
    saving: Future | None = None
    unsaved = False
    stats_at = start + STATS_INTERVAL
    frames, busy_total, busy_max, limiter_min = 0, 0.0, 0.0, 1.0
    try:
        while not stopping:
            now = time.monotonic()
            dt, last = now - last, now
            if seconds is not None and now - start >= seconds:
                break

            while True:
                try:
                    engine.handle(commands.get_nowait())
                except queue.Empty:
                    break
            if control:
                drain_control_socket(control, engine)
            if api:
                api.apply(engine)

            if drawings.version != drawings_seen:
                # The new list first. Home Assistant refuses a state that is not in the
                # list it has, so the state goes out again once it has the new one.
                drawings_seen = drawings.version
                if bridge:
                    bridge.announce_drawings()
                republish_at = now + SETTLE_SECONDS
            if republish_at is not None and now >= republish_at:
                republish_at = None
                engine.changed = True

            if bridge and (bridge.take_needs_state() or engine.changed):
                bridge.publish_state(engine)
            if engine.changed:
                engine.changed = False
                unsaved = True
            if (unsaved and now - last_save >= SAVE_INTERVAL
                    and (saving is None or saving.done())):
                saving = saver.submit(save_state, state_path, engine.snapshot())
                last_save, unsaved = now, False

            engine.render(dt)
            if api:
                api.answer(engine)           # after the frame went out

            busy = time.monotonic() - now
            frames += 1
            busy_total += busy
            busy_max = max(busy_max, busy)
            limiter_min = min(limiter_min, grid.limiter_scale)
            if now >= stats_at:
                log.info("frame time: average %.1f ms, worst %.1f ms (budget %.1f ms), "
                         "current limiter dimmed to %.0f%% at most", busy_total / frames * 1000,
                         busy_max * 1000, period * 1000, limiter_min * 100)
                stats_at = now + STATS_INTERVAL
                frames, busy_total, busy_max, limiter_min = 0, 0.0, 0.0, 1.0
            if busy < period:
                time.sleep(period - busy)
    finally:
        grid.off()                       # blank the bulbs on the way out
        saver.shutdown()                 # let a running save finish first
        save_state(state_path, engine.snapshot())
        if bridge:
            bridge.stop()
        if api:
            api.stop()
        if sports:
            sports.stop()
        if control:
            control.close()
