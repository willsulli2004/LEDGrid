"""The `ledgrid` command.

    ledgrid run                  start the daemon (the systemd service runs this)
    ledgrid run --sim            preview in the terminal, no LEDs needed
    ledgrid run --sim --no-mqtt  ...and no broker needed either
    ledgrid patterns             list the patterns
    ledgrid bench                measure how long each pattern takes to draw

These talk to the running daemon on this machine:

    ledgrid effect fire          any pattern name, or "shuffle"
    ledgrid speed 1.5            0.2-3
    ledgrid palette ocean
    ledgrid clock
    ledgrid team PHI             the NHL team to follow
    ledgrid number 42 [--seconds 10]
    ledgrid on | off
    ledgrid brightness 128       1-255
    ledgrid color ff8800

These pretend to be the Smart Home Hub, to try the displays without it:

    ledgrid test-timer 75        a countdown of 75 seconds (0 clears it)
    ledgrid test-ring on|off     the "timer finished" display
    ledgrid test-alarm on|off    the alarm display

And these pretend that a team is playing, for two minutes at most:

    ledgrid test-game live       also: goal, power-play, penalty-kill, stoppage,
                                 last-minutes, break, drop, overtime, away, win,
                                 loss, next, off

And these pretend that Home Assistant runs a stretch or meditation session, for ten
minutes at most:

    ledgrid test-session stretch [--paused]
                                 also: ready, position, ask, settle, breathe, quiet,
                                 ending, end, off
"""

import argparse
import json
import logging
import socket
import sys
import time
from pathlib import Path

from .config import load_config
from .palettes import PALETTES
from .patterns import REGISTRY
from .session_samples import SAMPLES as SESSION_SAMPLES
from .sports.nhl import NAMES
from .sports.samples import SAMPLES


def send(port: int, cmd: dict) -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(1.5)
    try:
        sock.sendto(json.dumps(cmd).encode(), ("127.0.0.1", port))
        reply = sock.recvfrom(4096)[0].decode()
    except OSError:
        print("No answer: is the daemon running? (ledgrid run)", file=sys.stderr)
        return 1
    finally:
        sock.close()
    if reply != "ok":
        print(f"Refused: {reply}", file=sys.stderr)
        return 1
    return 0


def bench(fps: int, frames: int = 240) -> int:
    """Time every pattern: drawing plus gamma, brightness and the current limiter.

    The write to the bulbs is not included; the daemon's own log line covers that.
    """
    from .grid import Grid, NullOutput
    from .patterns import Context, create

    budget = 1000 / fps
    print(f"{'pattern':<14}{'average':>10}{'worst':>10}   (ms per frame, budget {budget:.1f})")
    slow = 0
    for name in REGISTRY:
        grid = Grid(NullOutput())
        frame = create(name, Context())
        total = worst = 0.0
        for i in range(frames):
            start = time.perf_counter()
            frame(grid, i / fps, 1 / fps)
            grid.show()
            took = (time.perf_counter() - start) * 1000
            total += took
            worst = max(worst, took)
        flag = ""
        if worst > budget:
            slow += 1
            flag = "   TOO SLOW"
        print(f"{name:<14}{total / frames:>10.2f}{worst:>10.2f}{flag}")
    print(f"{len(REGISTRY)} patterns, {slow} over budget")
    return 1 if slow else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ledgrid", description="15x10 LED grid display")
    ap.add_argument("--config", type=Path, default=Path("config.toml"))
    ap.add_argument("--env", type=Path, default=Path(".env"))
    sub = ap.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="start the daemon")
    run_p.add_argument("--sim", action="store_true", help="preview in the terminal")
    run_p.add_argument("--no-mqtt", action="store_true", help="do not connect to the broker")
    run_p.add_argument("--headless", action="store_true",
                       help="draw to nothing (for measuring frame time)")
    run_p.add_argument("--seconds", type=float, help="stop after this long")
    run_p.add_argument("-v", "--verbose", action="store_true")

    sub.add_parser("patterns", help="list the patterns")
    sub.add_parser("bench", help="measure how long each pattern takes to draw")
    sub.add_parser("speed", help="effect speed, 0.2-3").add_argument("value", type=float)
    sub.add_parser("palette", help="palette for effects that use one").add_argument(
        "name", choices=list(PALETTES))
    sub.add_parser("effect", help="show a pattern").add_argument("name")
    sub.add_parser("clock", help="show the clock")
    sub.add_parser("team", help="the NHL team to follow").add_argument(
        "name", type=str.upper, choices=list(NAMES))
    num_p = sub.add_parser("number", help="show a number")
    num_p.add_argument("value")
    num_p.add_argument("--seconds", type=float, help="then go back to what was showing")
    sub.add_parser("on", help="switch the display on")
    sub.add_parser("off", help="switch the display off")
    sub.add_parser("brightness", help="set brightness, 1-255").add_argument("value", type=int)
    sub.add_parser("color", help="set the colour, hex like ff8800").add_argument("value")
    sub.add_parser("test-timer", help="show a countdown, as if the hub had a timer").add_argument(
        "seconds", type=float)
    sub.add_parser("test-ring", help="show the timer-finished display").add_argument(
        "state", choices=["on", "off"])
    sub.add_parser("test-alarm", help="show the alarm display").add_argument(
        "state", choices=["on", "off"])
    sub.add_parser("test-game", help="show a pretend game").add_argument(
        "kind", choices=[*SAMPLES, "off"])
    session_p = sub.add_parser("test-session", help="show a pretend stretch or meditation session")
    session_p.add_argument("phase", choices=[*SESSION_SAMPLES, "off"])
    session_p.add_argument("--paused", action="store_true", help="as it looks while paused")
    args = ap.parse_args(argv)

    if args.command == "patterns":
        for info in REGISTRY.values():
            note = ("  (uses the chosen colour)" if info.uses_color
                    else "  (uses the palette)" if info.uses_palette else "")
            print(f"{info.name:<13} {info.description}{note}")
        print(f"{len(REGISTRY)} patterns, plus \"shuffle\" which cycles through them")
        return 0

    try:
        cfg = load_config(args.config, args.env)
    except ValueError as err:
        print(f"Config problem: {err}", file=sys.stderr)
        return 2

    if args.command == "bench":
        return bench(cfg.fps)

    if args.command == "run":
        from .daemon import run
        logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                            format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)
        run(cfg, sim=args.sim, use_mqtt=not args.no_mqtt, headless=args.headless,
            seconds=args.seconds)
        return 0

    cmd = {
        "effect": lambda: {"cmd": "light", "state": "ON", "effect": args.name},
        "team": lambda: {"cmd": "sports_team", "team": NAMES[args.name]},
        "clock": lambda: {"cmd": "mode", "mode": "clock"},
        "number": lambda: {"cmd": "number", "value": args.value, "seconds": args.seconds},
        "on": lambda: {"cmd": "light", "state": "ON"},
        "off": lambda: {"cmd": "light", "state": "OFF"},
        "brightness": lambda: {"cmd": "light", "brightness": args.value},
        "color": lambda: {"cmd": "light", "color": args.value},
        "speed": lambda: {"cmd": "speed", "speed": args.value},
        "palette": lambda: {"cmd": "palette", "palette": args.name},
        "test-timer": lambda: {"cmd": "hub_timer", "data": {"timers": [
            {"state": "running", "ends_epoch": time.time() + args.seconds}] if args.seconds > 0
            else []}},
        "test-ring": lambda: {"cmd": "hub_timer", "data": {"timers": [],
                                                           "ringing": args.state == "on"}},
        "test-alarm": lambda: {"cmd": "alert", "state": args.state},
        "test-game": lambda: {"cmd": "test_game", "kind": args.kind},
        "test-session": lambda: {"cmd": "test_session", "phase": args.phase,
                                 "paused": args.paused},
    }[args.command]()
    return send(cfg.control_port, cmd)


if __name__ == "__main__":
    sys.exit(main())
