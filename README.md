# LED Grid

A 15×10 smart display made of 150 WS2811 bulbs on a Raspberry Pi 5, controlled from Home Assistant
over MQTT.

Status: **Part 1 (Home Assistant integration) and Part 2 (44 patterns, palettes, speed, shuffle) are
built. Part 3 is built on the grid side:** clock options, and showing the Smart Home Hub's alarms and
timers. The alarms work with the hub as it is. The timer countdown needs the hub to publish
`hub/timer/state`, which is a Smart Home Hub milestone (see "Following the Smart Home Hub").

## How it works

One daemon (`ledgrid run`) owns the LEDs. Nothing else touches the strip.

- A fixed-rate loop (40 frames a second) draws whatever is showing.
- Priority, highest first: alarm ringing → timer finished → a stretch or meditation session → a number
  shown for a few seconds → a timer counting down → your team's game → the mode you chose (effect, clock,
  number, sports, drawing). Alarms, a finished timer and a session show even when the display is switched off; a countdown shows only while it is on. When they end, what
  was showing before comes back.
- The grid sets no alarms or timers. It shows the Smart Home Hub's.
- Every frame goes through gamma correction, then brightness (your setting, under the cap in the
  config), then the current limiter.
- What was showing is saved in `state/state.json`, so it comes back after a restart.

| File | What it holds |
|---|---|
| `ledgrid/layout.py` | bulb positions (`xy_to_index`) |
| `ledgrid/grid.py` | frame buffer, and the outputs: real bulbs, terminal preview, none |
| `ledgrid/power.py` | current limiter |
| `ledgrid/patterns/` | the patterns and their registry |
| `ledgrid/palettes.py`, `ledgrid/noise.py` | colour palettes and smooth noise for the patterns |
| `ledgrid/digits.py` | digit font, numbers, clocks |
| `ledgrid/modes.py` | what shows when (priority) |
| `ledgrid/hub.py` | follows the Smart Home Hub's alarm and timer messages |
| `ledgrid/session.py`, `ledgrid/session_screens.py` | the stretch and meditation session, and its screens |
| `ledgrid/engine.py` | the display's state, commands, drawing |
| `ledgrid/mqtt.py` | Home Assistant discovery, state and commands |
| `ledgrid/api.py` | HTTP API for hand-drawn frames |
| `ledgrid/drawings.py` | the saved drawings |
| `ledgrid/sports/` | follows your teams' games and draws the scoreboard |
| `ledgrid/daemon.py` | the main loop |
| `ledgrid/__main__.py` | the `ledgrid` command |

## Power: read this first

150 bulbs at full white draw about 9 A. The Pi's 5V pins cannot supply that.

- `max_amps` in the config is the limit for the whole grid. Frames that would draw more are dimmed.
- The default is **1.0 A**, for bulbs powered from the Pi's 5V pin. Do not raise it on that wiring.
- With a separate 5V supply wired to the bulbs (ground shared with the Pi), set `max_amps` to about
  80% of the supply's rating.
- The estimate assumes 60 mA per bulb at full white. It is an estimate, not a measurement.

## Try it on a laptop (no hardware)

    python -m venv .venv
    .venv\Scripts\pip install -e .[dev]        (Linux/macOS: .venv/bin/pip)
    .venv\Scripts\ledgrid run --sim --no-mqtt

That previews the grid in the terminal (it needs a truecolor terminal, such as Windows Terminal). In a
second terminal, control it:

    ledgrid patterns
    ledgrid effect fire          (any pattern name, or "shuffle")
    ledgrid speed 1.5
    ledgrid palette ocean
    ledgrid clock
    ledgrid number 42 --seconds 5
    ledgrid color ff8800
    ledgrid brightness 128
    ledgrid off

These commands reach the daemon on the same machine only (`control_port` in the config). Tests:
`python -m pytest`.

`ledgrid bench` draws every pattern 240 times and prints the average and worst time per frame. It
covers the drawing, gamma, brightness and current limiter, but not the write to the bulbs; the
daemon's once-a-minute log line covers the whole frame.

## Setup on the Pi

Starting from Raspberry Pi OS Lite 64-bit (Bookworm) with SSH working.

1. Copy this folder to the Pi as `~/ledgrid` (for example `scp -r` from the PC, or `git clone`).
2. Create the environment and install:

       cd ~/ledgrid
       python3 -m venv .venv
       .venv/bin/pip install -e .[pi]

   If `~/ledgrid/.venv` already exists with the Adafruit driver in it, only the last line is needed.
3. Copy the settings files and fill them in:

       cp config.example.toml config.toml
       cp .env.example .env
       chmod 600 .env
       nano .env

   `.env` holds the broker address and the grid's MQTT login. `config.toml` and `.env` are never
   committed.
4. In Home Assistant, add a login for the grid: **Settings → Add-ons → Mosquitto broker →
   Configuration → Logins**, a new entry with the username `ledgrid` and a password of your choice,
   then restart the add-on. Put the same password in `.env`.
5. Try it by hand first: `.venv/bin/ledgrid run -v`. The log should say
   `connected to the MQTT broker`. Stop it with Ctrl+C; the bulbs go dark.
6. Install the service: `bash deploy/install-service.sh`. It runs as your user, starts on boot,
   restarts on failure and blanks the bulbs when stopped. It also adds the udev rule that lets the
   `gpio` group use `/dev/pio0`. Log out and back in once if you were not in the `gpio` group.

Useful commands: `journalctl -u ledgrid -f` (log), `sudo systemctl restart ledgrid`,
`sudo systemctl stop ledgrid`. Once a minute the log reports the frame time and whether the current
limiter is dimming.

## Update to the session version, and back

For a Pi that runs 0.2.0 already, use "Update from 0.2.0 to 0.2.1" below.

Run these on the Pi, one step at a time, with no alarm or timer running. Each step says what must appear.
If something else appears, stop there. Nothing is changed before step 5.

**1. Compare the running code with the `pi-current` branch.**

    git clone -b pi-current https://github.com/willsulli2004/ledgrid.git ~/ledgrid-check
    diff -rq ~/ledgrid ~/ledgrid-check -x .git -x .env -x config.toml -x state -x .venv -x __pycache__ -x '*.egg-info'

Must print: nothing after the clone, or only dotfiles such as `.gitignore`. **Anything else: stop.** The Pi
then has changes that the new version lacks.

**2. Keep a copy of everything.**

    test -e ~/ledgrid-before-session && echo "STOP: there is a copy already" || { cp -a ~/ledgrid ~/ledgrid-before-session && echo "copy made"; }

Must print: `copy made`.

**3. Download the new version next to it.**

    git clone -b milestone/M2-session-screens https://github.com/willsulli2004/ledgrid.git ~/ledgrid-new

**4. Check that the service runs the code in `~/ledgrid`.**

    ~/ledgrid/.venv/bin/python -I -c "import ledgrid; print(ledgrid.__file__)"

Must print a path that ends in `/ledgrid/ledgrid/__init__.py`, without `site-packages`.

**5. Put the new code in place.** This leaves `config.toml`, `.env`, `state/` and `.venv/` alone.

    sudo systemctl stop ledgrid
    git -C ~/ledgrid-new archive HEAD | tar -x -C ~/ledgrid
    diff -rq ~/ledgrid ~/ledgrid-new -x .git -x .env -x config.toml -x state -x .venv -x __pycache__ -x '*.egg-info'
    since=@$(date +%s.%6N)
    sudo systemctl start ledgrid
    timeout 30 journalctl -u ledgrid -f --no-tail --since "$since"

The `diff` must print nothing. The last command shows the log from this start on, for 30 seconds. It must
show `ledgrid 0.2.1` and `connected to the MQTT broker`, and the grid must show what it showed before.

**6. Try a screen.**

    cd ~/ledgrid
    .venv/bin/ledgrid test-session stretch

Look at the grid first: the name comes in from the right and passes by without stopping. Only then switch
it off:

    .venv/bin/ledgrid test-session off

**Going back** to the version from before, with today's settings and drawings:

    sudo systemctl stop ledgrid
    cd ~ && mv ~/ledgrid ~/ledgrid-session && cp -a ~/ledgrid-before-session ~/ledgrid && rm -rf ~/ledgrid/state && cp -a ~/ledgrid-session/state ~/ledgrid-session/config.toml ~/ledgrid/ && echo "back in place"
    since=@$(date +%s.%6N)
    sudo systemctl start ledgrid
    timeout 30 journalctl -u ledgrid -f --no-tail --since "$since"

Must print `back in place`, and the log must show `connected to the MQTT broker` without a version line
(the old version prints none).

**If `back in place` does not appear:** an error that starts with `mv:` means that nothing was changed. After
any other error, put the session version back. Your files are safe in `~/ledgrid-session`.

    sudo systemctl stop ledgrid
    test -d ~/ledgrid-session && rm -rf ~/ledgrid && mv ~/ledgrid-session ~/ledgrid && echo "session version is back"
    sudo systemctl start ledgrid

**Before doing all six steps again:** go back first, check that the old version works, then remove the folders from last time:

    rm -rf ~/ledgrid-check ~/ledgrid-new ~/ledgrid-before-session ~/ledgrid-session

## Update from 0.2.0 to 0.2.1

In 0.2.1 the name of a stretch passes by without stopping. Nothing else changes. Run these on the Pi, one step
at a time, with no alarm or timer running. If something else appears than the step says, stop there. Nothing
that runs is changed before step 3. `~/ledgrid-before-session`, `config.toml`, `.env`, `state/` and `.venv/`
stay as they are.

**1. Check the start.**

    grep -H "^__version__" ~/ledgrid/ledgrid/__init__.py
    diff -rq ~/ledgrid ~/ledgrid-new -x .git -x .env -x config.toml -x state -x .venv -x __pycache__ -x '*.egg-info'
    test -f ~/ledgrid-before-session/ledgrid/__init__.py && echo "old version is there"

Must print: a line with `0.2.0`, then only `old version is there`.

**2. Download the new version.**

    git -C ~/ledgrid-new pull --ff-only
    grep -H "^__version__" ~/ledgrid-new/ledgrid/__init__.py

Must print: `Fast-forward` among the lines from git, and at the end a line with `0.2.1`.

**3. Put the new code in place.**

    sudo systemctl stop ledgrid
    git -C ~/ledgrid-new archive HEAD | tar -x -C ~/ledgrid
    diff -rq ~/ledgrid ~/ledgrid-new -x .git -x .env -x config.toml -x state -x .venv -x __pycache__ -x '*.egg-info'
    since=@$(date +%s.%6N)
    sudo systemctl start ledgrid
    timeout 30 journalctl -u ledgrid -f --no-tail --since "$since"

The `diff` must print nothing. The log, shown for 30 seconds, must show `ledgrid 0.2.1` and
`connected to the MQTT broker`, and the grid must show what it showed before.

**4. Look at the name.** It must pass by without stopping, also when it starts again.

    cd ~/ledgrid
    .venv/bin/ledgrid test-session stretch

Look at the grid first: the name comes in from the right and passes by without stopping. Only then switch
it off:

    .venv/bin/ledgrid test-session off

**If something is wrong,** use "Going back" above. It puts back the version from before the sessions, as it did
with 0.2.0.

## Config file

`config.toml` (copy of `config.example.toml`):

| Setting | Default | Meaning |
|---|---|---|
| `pin` | `"D18"` | data pin (`board.D18` = GPIO18) |
| `fps` | `40` | frames a second |
| `max_brightness` | `0.5` | hard cap, 0–1; Home Assistant's slider works under it |
| `max_amps` | `1.0` | current limit for the whole grid (see Power) |
| `ma_per_bulb`, `idle_ma_per_bulb` | `60`, `1` | what the current estimate assumes |
| `primary_color` | orange | the colour before Home Assistant sets one |
| `default_effect` | `"rainbow"` | the effect before Home Assistant picks one |
| `shuffle_exclude` | `["solid"]` | patterns the `shuffle` effect skips |
| `timezone` | `"America/Los_Angeles"` | the clock's time zone, whatever the Pi's own is |
| `clock_layout`, `clock_24h` | `"inline"`, `false` | first-run defaults; afterwards set in Home Assistant |
| `hub_topic_prefix` | `"hub"` | where the Smart Home Hub publishes (`hub/alarm/...`, `hub/timer/state`) |
| `alarm_timeout_minutes`, `timer_ring_timeout_minutes` | `35`, `30` | stop showing an alarm or a timer ring if the hub's stop never arrives |
| `sports_teams` | `["nhl:VGK"]` | teams whose games take over the display. The first is the starting choice for the Team dropdown; any others are always followed; `[]` = none |
| `state_file` | `"state/state.json"` | where the last state is kept |
| `control_port` | `8765` | local port for the `ledgrid` commands |
| `api_port` | `8766` | local port for the frame API; `0` switches it off |
| `device_id`, `device_name`, `discovery_prefix` | `ledgrid`, `LED Grid`, `homeassistant` | MQTT names |

`.env`: `MQTT_HOST`, `MQTT_PORT`, `MQTT_USERNAME`, `MQTT_PASSWORD`.

## Home Assistant entities

The device **LED Grid** appears by itself under **Settings → Devices & services → MQTT** when the
daemon connects. Nothing in Home Assistant's config needs to change.

| Entity | Type | What it does |
|---|---|---|
| LED Grid | light | on/off, brightness, colour, and the effect list (`shuffle` plus every pattern in the registry). Picking an effect switches to effect mode. The colour is used by the clock, numbers and patterns marked "uses the chosen colour" (`ledgrid patterns` lists which). |
| Effect | select | the same effect list as a dropdown on the device page. Picking one switches the display on and to effect mode. |
| Effect speed | number | 0.2 to 3; 1 is normal. Applies to effects only. |
| Palette | select | the colours for patterns marked "uses the palette" (17 of them: `ledgrid patterns` lists which). It is greyed out (unavailable) while the current effect has fixed colours; it is also greyed out during `shuffle`, which picks a random palette for each palette pattern and leaves your own choice alone. |
| Saved drawing | select | the drawings saved with the frame API, newest first. Picking one switches the display on and shows it. It has no value while something else is showing, and is greyed out while nothing is saved. New, renamed and deleted drawings appear by themselves. |
| Shuffle interval | number | seconds each pattern shows in the `shuffle` effect. Which patterns it skips is `shuffle_exclude` in the config. |
| Mode | select | `effect`, `clock`, `number`, `sports`, `drawing`, `off`. `sports` is the scoreboard, also between games (then it shows the next one). `drawing` shows the last frame sent to the frame API. `off` is the same as switching the light off; switching it on again returns to the last mode. |
| Number | number | the number to show, −999 to 9999. Setting it shows it. |
| Number display time | number | seconds a number stays before the display goes back; `0` = it stays (switches to number mode). |

| Clock layout | select | `inline` (H:MM) or `stacked` (hours over minutes). |
| Clock 24-hour | switch | 24-hour or 12-hour clock. |
| Clock colour | select | `light colour` (the light's colour, with minutes in the opposite hue) or `rainbow`. Also used by the timer countdown. |
| Show hub timers / Show hub alarms | switch | whether the grid shows the hub's timers and alarms. Both on by default. |
| Team | select | the NHL team the grid follows. Switching takes effect at once, also in the middle of a game. Good for trying sports mode on any game that is on. |
| Auto sports mode | switch | on: the grid switches to the scoreboard when one of your teams plays. On by default. |
| Final score display time | number | minutes the final score stays up, 0 to 180. 10 by default. |
| Puck drop after start time | number | minutes from the listed start of a game to the real puck drop, for the first countdown. 8 by default. |
| Game | sensor | the game in one line, such as `VGK vs SJS 2-1 period 2, VGK power play`. Useful in automations. |
| Alert | switch | on shows the alarm display until switched off, so an automation can use the grid as an alert. |
| Showing | sensor | what is on the display now: `alarm`, `timer_done`, `session`, `number`, `timer`, `effect`, `clock`, `sports`, `drawing`, `off`. |
| Hub status | sensor | what the grid believes the hub is doing: `idle`, `timer running`, `timer paused`, `timer ringing`, `alarm ringing`. |

The clock always shows Pacific time (`timezone` in the config), whatever the Pi's own time zone is,
and follows daylight saving by itself. It relies on the Pi's clock being right: `timedatectl` should
say `System clock synchronized: yes`.

The device shows as unavailable when the daemon stops or the Pi loses power (MQTT last will).

To push a number from an automation with its own display time, publish to `ledgrid/show_number`:

    action: mqtt.publish
    data:
      topic: ledgrid/show_number
      payload: '{"value": 72, "seconds": 10}'

A value that does not fit shows a red X instead.

## Following the Smart Home Hub

The grid listens on the same broker for the hub's messages. It never publishes to them.

| Topic | Retained | Payload | What the grid does |
|---|---|---|---|
| `hub/alarm/start` | no | `{"alarm_id": "alarm-1795618800", "ts": "2026-11-28T15:00:00Z"}` | shows the alarm display. Ignored if `ts` is over 60 s old. |
| `hub/alarm/stop` | no | `{"alarm_id": "...", "reason": "caught" \| "user" \| "timeout", "ts": "..."}` | goes back to what was showing. |
| `hub/alarm/schedule` | yes | `{"alarms": [...], "next_epoch": 1795618800 \| null, ...}` | remembered; not shown yet. |
| `hub/timer/state` | yes | see below | shows the countdown, or the timer-finished display. |

`hub/timer/state` is the whole picture each time, sent only when something changes:

    {
      "timers": [
        {"id": "abc", "name": "pizza", "state": "running", "ends_epoch": 1795618800},
        {"id": "def", "name": "", "state": "paused", "seconds_left": 240}
      ],
      "ringing": false,
      "ts": "2026-12-12T20:00:00Z"
    }

- A running timer carries the moment it ends (seconds since 1970, UTC). The grid counts down by its
  own clock, so both machines need the right time (NTP).
- `ringing` is true while the hub rings for a finished timer.
- With several timers the grid shows the running one that ends first; a paused one shows only when
  none is running.
- Countdown format: `H:MM` with an hour or more left, `MM:SS` under an hour, big seconds for the last
  99, flashing for the last 10. A paused timer is dim and pulses slowly.
- No timers and `"ringing": false` clears the display.

To try the displays without the hub, on the Pi: `ledgrid test-timer 75`, `ledgrid test-ring on` /
`off`, `ledgrid test-alarm on` / `off`.

## Stretch and meditation sessions

Home Assistant runs the session and keeps its clock. The grid only draws it, from one MQTT message on
`ledgrid/session/set` (JSON, not retained):

    {"phase": "stretch", "name": "Child's pose", "ends_epoch": 1798500000.0, "paused": false,
     "seconds_left": null, "progress": 0.42, "color": [255, 120, 0], "brightness": 128,
     "started_epoch": 1798499940.0, "in_s": 4, "out_s": 6, "stats": null}

- Each message is the whole picture. Send it at every change and every 10 s: after 30 s without one the
  grid drops the session and shows what it showed before. `{"phase": "none"}` ends it at once.
- A session shows on a grid that is switched off, too. Mode, power and brightness stay as they were, and
  changes made during a session show afterwards.
- A message that cannot be used is refused with a warning in the log, and does not count for the 30 s.

| Field | Meaning |
|---|---|
| `phase` | `ready`, `position`, `stretch`, `ask`, `settle`, `breathe`, `quiet`, `ending`, `end` or `none` |
| `name` | the text on top. Accents are dropped, and other characters the font lacks become spaces |
| `ends_epoch` | when the phase ends (seconds since 1970). Needed by `ready`, `position`, `stretch` and `quiet` |
| `paused`, `seconds_left` | while paused, `seconds_left` holds the time left and `ends_epoch` is null |
| `progress` | share of the routine done, 0 to 1 |
| `color`, `brightness` | the look; brightness 1 to 255, under `max_brightness` and the current limiter like everything else |
| `started_epoch` | when the phase began. The breathing and the two end screens follow it. After a pause, move it on by the length of the pause |
| `in_s`, `out_s` | the breath, 0.5 to 60 s each. Needed by `breathe` |
| `stats` | only with `end`: `{"stretch": {"streak": 12, "week": [1,1,0,1,0,0,0], "month": 18}, "meditation": {...}}`. Weeks start on Monday |

| Phase | Screen |
|---|---|
| `ready`, `position`, `stretch` | the name passes by on top at one steady speed, without stopping; below it the seconds, or M:SS above 99 (9:59 at most). The outer columns fill from the bottom with `progress`. In `position` the time is dim |
| `ask` | a pulsing question mark |
| `settle`, `ending` | a still, soft glow |
| `breathe` | a glow that grows over `in_s` and shrinks over `out_s` |
| `quiet` | the minutes left, rounded up |
| `end` | 5 s: the stretching streak left, the meditation streak right in the opposite colour, and a dot per weekday for each (row 7 stretching, row 9 meditation). Then the days this month. If a streak is 100 or more, the two show one after the other |
| any, paused | the same screen, dimmed and pulsing slowly |

Try it without Home Assistant, on the Pi: `ledgrid test-session stretch`, also `ready`, `position`,
`ask`, `settle`, `breathe`, `quiet`, `ending`, `end` and `off`. Add `--paused` to see it paused. It ends by
itself after ten minutes, or when a real session starts.

## Sports mode

When a team in `sports_teams` starts playing, the grid switches to the scoreboard by itself. It stays
through the intermissions, keeps the final score up for a while, then goes back to what was showing.

- The grid must be on. A game does not switch it on, and alarms and hub timers still show in front.
- Picking an effect, the clock or a drawing during a game leaves the game for good. Set Mode to
  `sports` to go back to it.
- The home team's score is on the left. Yours is always in your team's colour; the other team has its
  own (white if it would look like yours). Between them is a dot per period, below them the clock.

| When | Screen |
|---|---|
| Normal play | the score and the clock; the clock flashes in the last two minutes of a period |
| Your team scores | an explosion with GOAL, the scorer's number, then the new score flashing. The number comes a little later if the league has not named the scorer yet |
| The other team scores | their score flashes |
| Power play | its time left in your colour, under a draining bar |
| Penalty kill | its time left in red, over moving red and white stripes |
| Long stoppage (TV or team timeout, injury, review) | SHOTS, HITS, BLOCKS, FACEOFFS slide by, each followed by both teams' numbers, until play resumes |
| Intermission | the score and the time left, which freeze over into a sheet of ice within a minute. A Zamboni drives over it twice: the first pass thaws it halfway, the second fully. Then it starts again |
| Two minutes before each puck drop | a countdown between the team colours; at 0 the puck waits |
| Win | fireworks, taking turns with the final score |
| Loss | the final score |
| Mode `sports` before a game | both colours and the start time, or the date if it is not today |

- The puck drops some minutes after the listed start. **Puck drop after start time** in Home Assistant
  (8 minutes by default) sets what the first countdown aims for. Later ones use the league's clock.
- `-- --` as the clock means no news from the league for two minutes.

The data comes from the feed behind nhl.com. It needs no account, and nothing is sent but the request
for the team. It is not an official, documented service, so it can change without notice. The league
refreshes it about every ten seconds, so the score is a little behind the arena. It can still be ahead
of a streamed broadcast.

Try it without a game: `ledgrid test-game live`, also `goal`, `power-play`, `penalty-kill`,
`stoppage`, `last-minutes`, `break`, `drop`, `overtime`, `away`, `win`, `loss`, `next` and `off`. A pretend game ends by itself after two minutes.

To follow a second team all the time, add it to `sports_teams`, for example `["nhl:VGK", "nhl:UTA"]`. Another sport: a new
module next to `ledgrid/sports/nhl.py` (see `ledgrid/sports/__init__.py`).

## Frame API (hand-drawn frames)

The daemon serves a small HTTP API, so a phone widget can draw on the grid. It is part of
`ledgrid.service`: nothing extra to start.

| Request | Reply |
|---|---|
| `POST /frame` with `{"pixels": ["#RRGGBB", ...]}` | `{"ok": true}` once the frame is showing; 400 with `{"ok": false, "error": "..."}` if the body is wrong |
| `GET /frame` | `{"pixels": [...], "mode": "drawing"}`: what is on the grid now, whatever is showing |

- Exactly 150 colours, row by row from the **top-left**: `index = row * 15 + col`. `#000000` is off.
- A frame switches the display on and to `drawing` mode, and stays until the mode changes. It
  survives a restart.
- Brightness, gamma and the current limiter apply as they do to everything else. `GET` returns the
  colours before those, so it returns what was sent.
- Alarms, finished timers, sessions and countdowns still show in front. The reply then adds
  `"covered_by": "alarm"` (or `timer`, `timer_done`, `session`), and the drawing appears when they end.
- In `GET`, `mode` is the same as the Showing sensor.

### Saved drawings

| Request | What it does | Reply |
|---|---|---|
| `POST /drawings` with `{"pixels": [...], "name": "Heart"}` | saves; does not change the display | `{"ok": true, "drawing": {"id", "name", "saved_at", "pixels"}}` |
| `GET /drawings` | lists them, newest first | `{"drawings": [{"id", "name", "saved_at", "pixels"}, ...]}` |
| `POST /drawings/<id>/show` | puts one on the grid | the same as `POST /frame` |
| `POST /drawings/<id>/delete` | deletes one for good | `{"ok": true}` |

- `name` is optional, up to 40 characters. Without it the drawing is called `Drawing 1`, `Drawing 2`...
  A name that is taken gets a number: `Heart (2)`. Nothing is ever replaced.
- Saving the same picture again does not make a copy. With a new name, it renames the saved one.
- Errors are `{"ok": false, "error": "..."}`: 400 for a bad or empty drawing, 404 for an unknown id,
  409 when 100 are saved.
- They are kept on the Pi in `state/drawings.json`. Copy that file somewhere before reflashing the SD
  card.

The API listens on `127.0.0.1` only and has no login. Tailscale puts HTTPS in front of it and is the
protection: **any device on your tailnet can draw on the grid and delete saved drawings.** Use `tailscale serve`, never
`tailscale funnel`, which would put it on the public internet. One-time setup on the Pi:

    curl -fsSL https://tailscale.com/install.sh | sh
    sudo tailscale up
    sudo tailscale serve --bg 8766
    tailscale serve status

`--bg` keeps the setting across restarts. `serve status` prints the address and should say
`tailnet only`. The first request can be slow while the certificate is made.

Check it from any other tailnet device with Python; it shows three test frames, reads them back, then
saves a test drawing and deletes it again:

    python tools/check_api.py https://ledboard.<tailnet>.ts.net

## Adding a pattern

Add a function to any file in `ledgrid/patterns/` (or a new file there). That is all: it is picked up
automatically and appears in Home Assistant's effect list after the daemon restarts.

    from ..layout import COLS, ROWS
    from . import pattern

    @pattern("stripes", "Diagonal stripes in the chosen colour", uses_color=True)
    def stripes(ctx):
        def frame(g, t, dt):
            for y in range(ROWS):
                for x in range(COLS):
                    g.set(x, y, ctx.color if (x + y + int(t * 4)) % 4 < 2 else (0, 0, 0))
        return frame

- `frame(g, t, dt)`: `t` is seconds since the pattern started, `dt` seconds since the last frame.
- Draw with `g.set`, `g.add`, `g.fill`, `g.fade`, `g.clear`; `(0, 0)` is the top-left, values 0–255.
- `ctx.color` is the colour picked in Home Assistant, read live (mark the pattern `uses_color=True`).
- `ctx.palette(pos)` is a colour from the chosen palette; `pos` wraps around at 1 (mark it
  `uses_palette=True`).
- The speed setting is already applied to `t` and `dt`; a pattern does nothing for it.
- Helpers in `ledgrid/patterns/__init__.py`: `Ticker` runs a simulation at its own rate, `glow` draws
  a soft dot between pixels. `ledgrid/noise.py` has `noise3` for organic motion.
- Run `ledgrid bench` to see its frame time.
- Check it with `ledgrid run --sim --no-mqtt` and `ledgrid effect stripes`.

## Troubleshooting

| Problem | What to check |
|---|---|
| `/dev/pio0` missing | Update the Pi (`sudo apt update && sudo apt full-upgrade`, then reboot): the PIO driver needs a recent kernel and firmware. |
| Permission denied on `/dev/pio0` | Run `deploy/install-service.sh` (it adds the udev rule), check `groups` lists `gpio`, then log out and in. |
| LEDs dark | Is the light on in Home Assistant? `journalctl -u ledgrid -f` for errors. Check the 5V supply, the shared ground and the data wire on GPIO18. If the log says the limiter is at 0%, `max_amps` is too low. |
| Wrong colours | The bulbs are RGB order; this is set in `ledgrid/grid.py` (`pixel_order`). |
| Flicker | Likely the 3.3V data signal or the power wiring, not software. A level shifter on the data wire is the fix. |
| Dimmer than expected | The current limiter is working: the log shows its percentage once a minute. See Power. |
| Not in Home Assistant | Check `.env`, the `ledgrid` login in the Mosquitto add-on, and the log for `connected to the MQTT broker`. |
| `ledgrid effect ...` says no answer | The daemon is not running on this machine, or `control_port` differs. |
