# Ideas for later

Features that could be built on the grid. Nothing here is planned or started. Written December 12th,
2026, after Parts 1 to 3 were working.

Suggested order: scrolling text first, because named timers, weather, scores and notifications all
build on the letter font. Then night mode and the sunrise ramp, which are small and use data the
grid already has.

## Best value

### Scrolling text
A message that scrolls across the grid, pushed from Home Assistant the way a number is today.
- **Uses:** "Laundry done", a doorbell notice, a song title, a sports score.
- **Needs:** letters added to the 3×5 font in `ledgrid/digits.py` (it has digits and a minus sign
  only). That is the main work.
- **Shape:** a text entity plus a JSON topic like `ledgrid/show_number`, with an optional number of
  repeats before the display goes back to what it showed.

### Next-alarm glance and sunrise ramp
The grid already receives the hub's next alarm time (`hub/alarm/schedule`) and keeps it in
`HubState.next_alarm_epoch`, but shows nothing.
- **Glance:** a small dot on the clock while an alarm is set.
- **Sunrise ramp:** a warm brightness ramp over N minutes before the alarm. This was in the original
  brief and was dropped when the grid changed to mirroring the hub. The `sunrise` pattern could be
  the starting point.
- **Settings in Home Assistant:** a switch for each, and the ramp's length in minutes.

### Night mode
Dim the display, or switch to a dim red clock, at night.
- **Trigger options:** set hours, a Home Assistant entity such as a "bedtime" helper, or the sun.
- **Open question:** whether alarms and a finished timer still show at full brightness (they do
  today, even when the display is off).

### Named timers
The hub already sends each timer's name ("pizza") in `hub/timer/state`, and the grid stores it.
- Show the name briefly when a timer starts and when it finishes.
- **Needs:** the letter font from scrolling text.

## Ties into the rest of the smart home

### Jarvis status
Mirror the satellite's listening, thinking and speaking states as a border or a pulse, so the grid
reacts to "Hey Jarvis".
- **Needs a hub change:** the satellite does not publish those states today. It would be a Smart
  Home Hub milestone like M8b, which did the same for timers.

### Robot chase display
During an alarm the robot publishes `alarmbot/state` and `alarmbot/telemetry`. The grid could show a
chase timer, and "caught" when the alarm is stopped that way, in place of the plain alarm display.
- `hub/alarm/stop` already carries the reason (`caught`, `user`, `timeout`).

### Weather scene
Pick the matching pattern from a Home Assistant weather entity: `rain`, `snow`, `sunrise`, and the
temperature as a number. The patterns exist.
- **Simplest form:** a Home Assistant automation that sets the Effect dropdown, with no change to
  the grid at all.

### Plugin output
When the hub's Phase B game and sports plugins exist, the grid is a scoreboard: the score in "guess
the song", or a team's score from the sports plugin.
- **Needs:** scrolling text, or a two-number score layout.

## Smaller polish

- **Crossfade between effects** in place of a hard cut. Most noticeable in shuffle.
- **Shuffle favourites from Home Assistant**, replacing `shuffle_exclude` in `config.toml`.
- **A current-draw sensor:** the limiter's estimate in amps and how far it dimmed, as Home Assistant
  sensors. It would also show what a separate 5V supply would gain.
- **Pixel art frames:** small saved images or short animations, pushed as a list of colours.
- **Music reaction:** the `equalizer` pattern is fake. A real one needs audio into the Pi, such as a
  USB microphone, so it is a hardware addition as well.

## Hardware

- **A separate 5V supply for the bulbs.** They run from the Pi's 5V pin under a 1.0 A limit, so
  bright patterns are dimmed. With a supply wired to the bulbs and ground shared with the Pi, raise
  `max_amps` in `config.toml` to about 80% of the supply's rating (see "Power" in the README).
