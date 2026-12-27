"""Sports mode: reading the NHL feed, following a game, and the scoreboard."""

import json
from dataclasses import replace
from zoneinfo import ZoneInfo

import pytest

from ledgrid import mqtt
from ledgrid.config import Config
from ledgrid.engine import TEST_GAME_SECONDS, Engine
from ledgrid.grid import Grid, NullOutput
from ledgrid.layout import COLS, ROWS
from ledgrid.modes import Showing
from ledgrid.sports import Game, State, nhl
from ledgrid.sports.nhl import COLORS, WHITE, parse_live
from ledgrid.sports.samples import SAMPLES, sample
from ledgrid.sports.scoreboard import Scoreboard
from ledgrid.sports.tracker import IDLE_POLL, LIVE_POLL, LOST, WAIT_POLL, Tracker, parse_team

START = 1_797_000_000.0
START_TEXT = "2026-12-11T14:40:00Z"        # the same moment as START


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class Feed:
    """Stands in for the NHL: one game of VGK at home against SJS."""

    def __init__(self):
        self.state = "FUT"
        self.score = (0, 0)                # VGK, SJS
        self.more = {}
        self.broken = False
        self.calls = []
        self.listed = True

    def game(self):
        return {"id": 7, "gameState": self.state, "gameScheduleState": "OK",
                "startTimeUTC": START_TEXT,
                "homeTeam": {"id": 54, "abbrev": "VGK", "score": self.score[0], "sog": 10},
                "awayTeam": {"id": 28, "abbrev": "SJS", "score": self.score[1], "sog": 8}}

    def __call__(self, url):
        self.calls.append(url.rsplit("/", 1)[-1])
        if self.broken:
            raise OSError("no network")
        if "/scoreboard/" in url:
            return {"gamesByDate": [{"games": [self.game()] if self.listed else []}]}, 0.0
        return {**self.game(), **self.more}, 4.0


def live_data(**more):
    feed = Feed()
    feed.state = "LIVE"
    feed.score = (2, 1)
    return {**feed.game(), "periodDescriptor": {"number": 2, "periodType": "REG"},
            "clock": {"secondsRemaining": 600, "running": True, "inIntermission": False}, **more}


@pytest.fixture
def wall():
    return Clock(START - 3 * 3600)


@pytest.fixture
def feed():
    return Feed()


@pytest.fixture
def tracker(feed, wall):
    return Tracker(["nhl:VGK"], feed, wall)


@pytest.fixture
def engine(tracker, wall):
    return Engine(Config(), Grid(NullOutput()), mono=Clock(0.0), wall=wall, sports=tracker)


def show(engine):
    engine.render(0.025)
    return engine.showing


def go_live(feed, tracker, wall):
    feed.state = "LIVE"
    feed.more = {k: v for k, v in live_data().items() if k in ("periodDescriptor", "clock")}
    wall.now = START + 60
    tracker.step()


def finish(feed, tracker, wall):
    feed.state = "FINAL"
    wall.now += LIVE_POLL
    tracker.step()


def lit(engine):
    return {(x, y) for y in range(ROWS) for x in range(COLS) if any(engine.grid.buf[y][x])}


# ---- reading the feed ------------------------------------------------------------

def test_live_game_from_our_side_whether_home_or_away():
    data = live_data()
    ours = parse_live(data, "VGK", START)
    assert (ours.us.score, ours.them.score, ours.left) == (2, 1, ours.us)
    theirs = parse_live(data, "SJS", START)
    assert (theirs.us.score, theirs.them.score, theirs.right) == (1, 2, theirs.us)


@pytest.mark.parametrize("code,expected", [
    ("1451", "us"), ("1541", "them"),
    ("0651", None),                        # they pulled their goalie: not a power play
    ("0641", "them"), ("1560", None), ("1441", None),
])
def test_power_play_is_told_from_a_pulled_goalie(code, expected):
    game = parse_live(live_data(situation={"situationCode": code, "secondsRemaining": 70}),
                      "VGK", START)
    assert game.power_play == expected


def test_even_strength_and_missing_details():
    data = live_data()
    del data["clock"], data["periodDescriptor"]
    game = parse_live(data, "VGK", START)
    assert game.power_play is None and game.period == 0 and game.clock_left(START + 9) == 0


def test_clock_runs_between_polls_and_stops_with_the_game():
    running = parse_live(live_data(), "VGK", START)
    assert running.clock_left(START + 7) == 593 and running.clock_left(START + 9999) == 0
    stopped = parse_live(live_data(clock={"secondsRemaining": 600, "running": False}), "VGK", START)
    assert stopped.clock_left(START + 7) == 600


def test_every_team_is_visible_and_never_looks_like_us():
    assert len(COLORS) == 32
    for team, color in COLORS.items():
        assert max(color) >= 140
        if team != "VGK":
            ours, theirs = nhl._colors("VGK", team)
            assert sum(abs(a - b) for a, b in zip(ours, theirs)) >= 120
    assert nhl._colors("VGK", "PIT")[1] == WHITE


# ---- following a game ------------------------------------------------------------

def test_polling_slow_then_close_to_the_start_then_fast(tracker, feed, wall):
    tracker.step()
    assert feed.calls == ["now"] and tracker.current().state is State.NEXT
    assert tracker._teams[0].due == wall.now + IDLE_POLL
    wall.now = START - 60                                    # the puck has not dropped
    tracker.step()
    assert feed.calls[-1] == "play-by-play" and tracker._teams[0].due == wall.now + WAIT_POLL
    go_live(feed, tracker, wall)
    assert tracker.current().state is State.LIVE
    assert tracker.current().at == wall.now - 4              # the league's cache was 4 s old
    assert tracker._teams[0].due == wall.now + LIVE_POLL
    count = len(feed.calls)
    tracker.step()                                           # not due yet
    assert len(feed.calls) == count


def test_the_end_is_remembered_and_then_it_polls_slowly(tracker, feed, wall):
    go_live(feed, tracker, wall)
    finish(feed, tracker, wall)
    ended = wall.now
    for _ in range(5):
        wall.now += IDLE_POLL
        tracker.step()
    game = tracker.current()
    assert game.state is State.FINAL and game.ended_at == ended
    assert feed.calls[-5:].count("play-by-play") == 0


def test_a_slow_schedule_does_not_restart_the_final_score(tracker, feed, wall):
    go_live(feed, tracker, wall)
    finish(feed, tracker, wall)
    ended = wall.now

    def lagging(url):
        feed.state = "LIVE" if "/scoreboard/" in url else "FINAL"
        return Feed.__call__(feed, url)

    tracker._fetch = lagging
    wall.now += WAIT_POLL
    tracker.step()
    assert tracker.current().ended_at == ended


def test_a_game_found_already_over_is_not_announced(tracker, feed, wall, engine):
    feed.state = "OFF"
    wall.now = START + 4 * 3600
    tracker.step()
    assert tracker.current().state is State.FINAL and tracker.current().ended_at is None
    assert show(engine) is Showing.EFFECT


def test_a_broken_feed_keeps_the_game_for_a_while(tracker, feed, wall):
    go_live(feed, tracker, wall)
    feed.broken = True
    for _ in range(60):
        wall.now = max(wall.now, tracker._teams[0].due)
        tracker.step()
        if wall.now < START + LOST:
            assert tracker.current() is not None
    assert tracker.current() is None
    feed.broken = False
    wall.now = tracker._teams[0].due
    tracker.step()
    assert tracker.current().state is State.LIVE


def test_no_games_at_all(tracker, feed):
    feed.listed = False
    tracker.step()
    assert tracker.current() is None


def test_team_names():
    assert parse_team("NHL:vgk") == ("nhl", "VGK")
    for bad in ("VGK", "chess:VGK", "nhl:"):
        with pytest.raises(ValueError):
            Config(sports_teams=[bad]).validate()


# ---- taking over the display -----------------------------------------------------

def test_the_game_takes_over_and_gives_the_display_back(engine, tracker, feed, wall):
    engine.handle({"cmd": "mode", "mode": "clock"})
    tracker.step()
    assert show(engine) is Showing.CLOCK
    go_live(feed, tracker, wall)
    assert show(engine) is Showing.SPORTS and engine.mode_name == "sports"
    assert mqtt.state_messages(engine.cfg, engine)["ledgrid/game/state"] == (
        "VGK vs SJS 0-0 period 2")
    finish(feed, tracker, wall)
    assert show(engine) is Showing.SPORTS
    wall.now += 9 * 60
    assert show(engine) is Showing.SPORTS
    wall.now += 2 * 60
    assert show(engine) is Showing.CLOCK and engine.mode_name == "clock"


@pytest.mark.parametrize("pick,shown", [
    ({"cmd": "light", "effect": "fire"}, Showing.EFFECT),
    ({"cmd": "mode", "mode": "clock"}, Showing.CLOCK),
    ({"cmd": "drawing", "pixels": ["#FF0000"] * 150}, Showing.DRAWING),
])
def test_picking_something_else_wins_until_sports_is_picked(engine, tracker, feed, wall, pick, shown):
    go_live(feed, tracker, wall)
    show(engine)
    engine.handle(pick)
    assert show(engine) is shown
    other = Engine(engine.cfg, Grid(NullOutput()), wall=wall, sports=tracker)
    other.restore(json.loads(json.dumps(engine.snapshot())))
    assert show(other) is shown                              # also after a restart
    engine.handle({"cmd": "mode", "mode": "sports"})
    assert show(engine) is Showing.SPORTS
    finish(feed, tracker, wall)
    wall.now += 11 * 60
    assert show(engine) is shown                             # the pick comes back after it


def test_brightness_does_not_end_it_and_off_stays_off(engine, tracker, feed, wall):
    engine.handle({"cmd": "light", "state": "OFF"})
    go_live(feed, tracker, wall)
    assert show(engine) is Showing.OFF
    engine.handle({"cmd": "light", "state": "ON", "brightness": 40})
    assert show(engine) is Showing.SPORTS


def test_auto_can_be_switched_off_and_sports_picked_by_hand(engine, tracker, feed, wall):
    engine.handle(mqtt.parse_command(engine.cfg, "ledgrid/sports_auto/set", "OFF"))
    go_live(feed, tracker, wall)
    assert show(engine) is Showing.EFFECT
    engine.handle({"cmd": "mode", "mode": "sports"})
    assert show(engine) is Showing.SPORTS


def test_alarms_and_timers_stay_in_front(engine, tracker, feed, wall):
    go_live(feed, tracker, wall)
    engine.handle({"cmd": "hub_timer", "data": {"timers": [
        {"state": "running", "ends_epoch": wall.now + 60}]}})
    assert show(engine) is Showing.TIMER
    engine.handle({"cmd": "alert", "state": "ON"})
    assert show(engine) is Showing.ALARM


# ---- the scoreboard --------------------------------------------------------------

def test_every_sample_draws_and_ends_by_itself(engine, wall):
    frames = set()
    for kind in SAMPLES:
        assert engine.handle({"cmd": "test_game", "kind": kind}) is None
        drawn = False
        for _ in range(80):                        # two seconds
            wall.now += 0.025
            assert show(engine) is Showing.SPORTS
            drawn = drawn or bool(lit(engine))
        assert drawn
        frames.add(tuple(engine.grid.hex_pixels()))
    assert len(frames) >= len(SAMPLES) - 1         # "goal" starts out as "live"
    wall.now += TEST_GAME_SECONDS + 1
    assert show(engine) is Showing.EFFECT


def test_clock_is_hidden_when_the_data_is_old(engine, tracker, feed, wall):
    go_live(feed, tracker, wall)
    show(engine)
    assert (7, 6) in lit(engine) and (4, 5) in lit(engine)
    wall.now += 200
    show(engine)
    assert {y for x, y in lit(engine) if y >= 5} == {6, 7, 8}     # two dashes and the colon


@pytest.mark.parametrize("score", [(0, 0), (9, 10), (12, 3), (123, 4)])
def test_big_scores_fit(engine, tracker, feed, wall, score):
    feed.score = score
    go_live(feed, tracker, wall)
    assert show(engine) is Showing.SPORTS


def test_sports_mode_with_no_game_known():
    engine = Engine(Config(), Grid(NullOutput()))
    engine.handle({"cmd": "mode", "mode": "sports"})
    assert show(engine) is Showing.SPORTS and lit(engine)


# ---- more from the feed ----------------------------------------------------------

def play(kind, team=None, **details):
    return {"typeDescKey": kind, "details": {"eventOwnerTeamId": team, **details}}


def test_hits_blocks_and_faceoffs_are_counted():
    game = parse_live(live_data(plays=[
        play("hit", 54), play("hit", 28), play("hit", 54), play("faceoff", 28),
        play("blocked-shot", 28, reason="blocked"),            # they shot, we blocked
        play("blocked-shot", 28, reason="teammate-blocked"),   # not a block
    ]), "VGK", START)
    assert (game.us.hits, game.us.blocks, game.us.faceoffs, game.us.shots) == (2, 1, 0, 10)
    assert (game.them.hits, game.them.blocks, game.them.faceoffs) == (1, 0, 1)


def test_the_scorer_is_named_only_for_the_latest_goal():
    roster = [{"playerId": 1, "sweaterNumber": 61}, {"playerId": 2, "sweaterNumber": 9}]
    first = play("goal", 54, scoringPlayerId=2, homeScore=1)
    second = play("goal", 54, scoringPlayerId=1, homeScore=2)
    theirs = play("goal", 28, scoringPlayerId=5, homeScore=2)

    def scorer(*plays):
        return parse_live(live_data(plays=list(plays), rosterSpots=roster), "VGK", START).scorer

    assert scorer(first, second, theirs) == 61
    assert scorer(first) is None                  # the score is 2, so the second is not in yet
    assert scorer() is None


@pytest.mark.parametrize("plays,running,expected", [
    ([play("stoppage", reason="tv-timeout")], False, True),
    ([play("stoppage", reason="icing", secondaryReason="tv-timeout")], False, True),
    ([play("stoppage", reason="player-injury"), play("penalty", 28)], False, True),
    ([play("stoppage", reason="chlg-hm-goal-interference")], False, True),
    ([play("stoppage", reason="icing")], False, False),
    ([play("stoppage", reason="tv-timeout"), play("faceoff", 54)], False, False),
    ([play("stoppage", reason="tv-timeout")], True, False),
    ([], False, False),
])
def test_long_stoppages(plays, running, expected):
    data = live_data(plays=plays, clock={"secondsRemaining": 600, "running": running})
    assert parse_live(data, "VGK", START).long_stop is expected


# ---- which screen when -----------------------------------------------------------

class Show:
    """A Scoreboard with a game and a clock that the test controls."""

    def __init__(self, kind="live"):
        self.now = START
        self.game: Game = sample(kind, START)(START)
        self.board = Scoreboard(lambda: self.game, lambda: self.now, ZoneInfo("UTC"),
                                lambda: False, lambda: 480.0)
        self.grid = Grid(NullOutput())

    def run(self, seconds=0.05):
        scenes = []
        for _ in range(round(seconds / 0.05)):
            self.now += 0.05
            self.board(self.grid, 0.0, 0.05)
            if not scenes or scenes[-1] != self.board.scene:
                scenes.append(self.board.scene)
        return scenes

    def change(self, us=None, **game):
        self.game = replace(self.game, at=self.now, us=replace(self.game.us, **(us or {})), **game)


@pytest.mark.parametrize("home,side", [(True, 0), (False, COLS - 1)])
def test_home_team_is_on_the_left(home, side):
    show = Show()
    show.change(home=home)
    show.run(1)
    column = {show.grid.buf[y][side] for y in range(5)} - {(0.0, 0.0, 0.0)}
    assert column == {COLORS["VGK"]}


def test_our_goal_then_the_number_then_the_board():
    show = Show()
    show.run(1)
    show.change(us={"score": 3})
    assert show.run(6) == ["goal", "board"]                 # the scorer is not known yet
    show.change(scorer=61)
    assert show.run(6) == ["goal", "board"]
    assert show.run(60) == ["board"]


def test_our_goal_with_the_scorer_known_at_once():
    show = Show()
    show.run(1)
    show.change(us={"score": 3}, scorer=61)
    assert show.run(8.5) == ["goal"] and show.run(2) == ["goal", "board"]


def test_no_party_for_their_goal_a_lower_score_or_a_game_joined_late():
    show = Show()
    show.run(1)
    show.change(them=replace(show.game.them, score=2))
    assert show.run(10) == ["board"]
    show.change(us={"score": 1})                            # a goal taken back
    assert show.run(10) == ["board"]


def test_overtime_winner_gets_the_goal_and_then_fireworks():
    show = Show("overtime")
    show.run(1)
    show.change(us={"score": 3}, state=State.FINAL)
    assert show.run(60)[:4] == ["goal", "board", "fireworks", "board"]


@pytest.mark.parametrize("kind,scene", [("power-play", "power"), ("penalty-kill", "kill")])
def test_penalty_runs_out_and_the_board_comes_back(kind, scene):
    show = Show(kind)
    assert show.run(62) == [scene, "board"]


def test_penalty_clock_stands_still_with_the_game_clock():
    show = Show("power-play")
    show.change(clock_running=False)
    assert show.run(90) == ["power"]


def test_stats_until_play_resumes():
    show = Show("stoppage")
    assert show.run(40) == ["stats"]
    show.change(long_stop=False, clock_running=True)
    assert show.run(5) == ["board"]


def test_intermission_then_the_countdown_then_play():
    show = Show("break")
    show.change(clock=180.0)
    assert show.run(61) == ["zamboni", "drop"]
    show.run(58)
    show.change(intermission=False, clock=1200.0, period=3)
    assert show.run(1) == ["board"]


def test_no_countdown_after_a_decided_game():
    show = Show("break")
    show.change(clock=0.0, period=3)
    assert show.run(5) == ["board"]
    show.change(us={"score": 1})                            # tied: overtime is coming
    assert show.run(5) == ["drop"]


def test_board_freezes_then_thaws_in_two_passes():
    from ledgrid.sports.scoreboard import FREEZE, ICE, SCRATCH, ZAMBONI_SPEED
    one_pass = 5 * (COLS + 4) / ZAMBONI_SPEED
    corner, empty = (0, 0), (9, 7)              # part of our score, and a dark bulb

    def picture():
        return [show.grid.buf[y][x] for y, x in (corner, empty)]

    show = Show("break")
    show.run(1)
    assert picture()[0][0] > 240 and max(picture()[1]) < 5
    show.run(FREEZE / 2)
    half_way = picture()
    assert ICE[0] < half_way[0][0] < 240 and max(half_way[1]) > 40
    show.run(FREEZE / 2 - 1.1)
    for x, y in ((x, y) for x in range(COLS) for y in range(ROWS)):     # a sheet of ice
        assert min(sum(abs(a - b) for a, b in zip(show.grid.buf[y][x], ice))
                   for ice in (ICE, SCRATCH)) < 12
    show.run(1.5)                               # in the first lane: only its rows thaw
    assert show.grid.buf[0][0][0] > 140 and show.grid.buf[2][0][0] < 100
    show.run(one_pass - 1.4)                    # half frozen everywhere
    assert 140 < picture()[0][0] < 180
    show.run(one_pass + 0.1)                    # and clear again
    assert picture()[0][0] > 240 and max(picture()[1]) < 5


def test_clock_flashes_only_in_the_last_two_minutes():
    def brightest(show):
        seen = set()
        for _ in range(20):
            show.run(0.05)
            seen.add(max(show.grid.buf[y][14][0] for y in range(5, ROWS)))
        return seen

    early, late = Show(), Show()
    early.run(1)
    late.change(clock=100.0)
    late.run(1)
    assert len(brightest(early)) == 1 and len(brightest(late)) == 2


def test_first_puck_drop_takes_over_before_the_game_is_live(engine, tracker, feed, wall):
    tracker.step()
    drop = START + engine.sports_drop_minutes * 60
    wall.now = drop - 130
    assert show(engine) is Showing.EFFECT
    wall.now = drop - 110
    assert show(engine) is Showing.SPORTS and engine._frame.scene == "drop"
    wall.now = drop + 300                                   # late, but still waiting
    assert show(engine) is Showing.SPORTS
    wall.now = drop + 3600                                  # it is not happening
    assert show(engine) is Showing.EFFECT


def test_drop_minutes_from_home_assistant(engine):
    engine.handle(mqtt.parse_command(engine.cfg, "ledgrid/sports_drop_minutes/set", "12"))
    assert engine.sports_drop_minutes == 12 and engine.snapshot()["sports_drop_minutes"] == 12


# ---- choosing the team -----------------------------------------------------------

def test_switching_teams_during_a_game(engine, tracker, feed, wall):
    cfg = engine.cfg
    assert mqtt.state_messages(cfg, engine)["ledgrid/sports_team/state"] == "Vegas Golden Knights"
    feed.score = (2, 1)
    go_live(feed, tracker, wall)
    show(engine)
    engine.handle({"cmd": "mode", "mode": "clock"})             # switched away from the game
    assert engine.handle(mqtt.parse_command(cfg, "ledgrid/sports_team/set", "San Jose Sharks")) is None
    assert tracker.current() is None and show(engine) is Showing.CLOCK
    tracker.step()                                              # due at once
    assert tracker.current().us.abbrev == "SJS" and tracker.current().us.score == 1
    assert show(engine) is Showing.SPORTS

    other = Engine(cfg, Grid(NullOutput()), wall=wall, sports=Tracker(["nhl:VGK"], feed, wall))
    other.restore(json.loads(json.dumps(engine.snapshot())))
    assert other.sports_team == "San Jose Sharks"
    assert "unknown team" in engine.handle({"cmd": "sports_team", "team": "Hartford Whalers"})


def test_a_late_reply_for_the_old_team_is_not_shown(tracker, feed, wall):
    go_live(feed, tracker, wall)
    old = tracker.games
    tracker.choose("nhl:PHI")
    tracker.games = old                                         # it arrives after the switch
    assert tracker.current() is None


def test_switching_sides_of_one_game_is_not_a_goal():
    show = Show()
    show.run(1)
    show.game = replace(show.game, us=replace(show.game.them, score=5), them=show.game.us)
    assert show.run(5) == ["board"]


def test_other_teams_from_the_config_stay(feed, wall):
    tracker = Tracker(["nhl:VGK", "nhl:UTA"], feed, wall)
    tracker.choose("nhl:UTA")
    assert [t.key for t in tracker._teams] == ["nhl:UTA"]
    tracker.choose("nhl:PHI")
    assert tracker.main == "nhl:PHI"


def test_every_team_has_a_name_and_a_colour():
    assert set(nhl.NAMES) == set(COLORS) and len(set(nhl.NAMES.values())) == 32


def test_the_thread_wakes_up_for_a_new_team():
    import time
    feed = Feed()
    tracker = Tracker(["nhl:VGK"], feed)
    tracker.start()
    time.sleep(0.2)
    before = len(feed.calls)
    tracker.choose("nhl:SJS")
    time.sleep(0.3)
    tracker.stop()
    assert before and len(feed.calls) > before
