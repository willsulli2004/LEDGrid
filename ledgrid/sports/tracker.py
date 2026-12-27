"""Follows the games of the teams in the config, in its own thread.

Between games it looks at the schedule every ten minutes. From just before the
start until the end it reads the live feed every ten seconds, which is as often as
the NHL refreshes it. The display only ever reads `games`, so a slow or broken
connection cannot hold it up.
"""

import gzip
import json
import logging
import threading
import time
import urllib.request
from dataclasses import replace
from typing import Callable

from . import Game, State, nhl

log = logging.getLogger(__name__)

LEAGUES = {"nhl": nhl}
# What Home Assistant's dropdown offers: name -> "nhl:VGK"
TEAMS = {name: f"{key}:{team}" for key, league in LEAGUES.items()
         for team, name in sorted(league.NAMES.items(), key=lambda item: item[1])}
LIVE_POLL = 10.0
WAIT_POLL = 30.0             # around the scheduled start
IDLE_POLL = 600.0
EARLY = 5 * 60.0             # start watching this long before the scheduled start
RECENT = 12 * 3600.0         # a finished game is "the" game this long after it started
LOST = 30 * 60.0             # no data for this long: stop believing a game is on


def parse_team(text: str) -> tuple[str, str]:
    """"nhl:VGK" -> ("nhl", "VGK")"""
    league, _, team = str(text).partition(":")
    if league.lower() not in LEAGUES or not team.strip():
        raise ValueError(f'sports_teams: {text!r} should look like "nhl:VGK"')
    return league.lower(), team.strip().upper()


def fetch_json(url: str) -> tuple[dict, float]:
    """The data, and how many seconds old the league's cache says it is."""
    request = urllib.request.Request(url, headers={"User-Agent": "ledgrid",
                                                   "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=10) as reply:
        body = reply.read()
        if reply.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        age = reply.headers.get("Age", "0")
        return json.loads(body), float(age) if age.isdigit() else 0.0


class _Team:
    def __init__(self, text: str) -> None:
        league, self.name = parse_team(text)
        self.key = f"{league}:{self.name}"
        self.league = LEAGUES[league]
        self.due = 0.0
        self.failures = 0


class Tracker:
    def __init__(self, teams: list[str], fetch=fetch_json,
                 wall: Callable[[], float] = time.time) -> None:
        self._teams = [_Team(t) for t in teams]
        self._fetch = fetch
        self._wall = wall
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.games: dict[str, Game] = {}        # team -> its game; replaced, never changed

    def start(self) -> None:
        threading.Thread(target=self._run, name="sports", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    @property
    def main(self) -> str:
        """The team that comes first, as "nhl:VGK"."""
        return self._teams[0].key

    def choose(self, text: str) -> None:
        """Follow another main team, starting now. The other teams in the config stay."""
        team = _Team(text)
        if team.key == self.main:
            return
        self.games = {k: g for k, g in self.games.items() if k != team.key}
        self._teams = [team] + [t for t in self._teams[1:] if t.key != team.key]
        self._wake.set()

    def current(self) -> Game | None:
        """The one game to care about: live, else just finished, else the next one."""
        # A reply for a team that was just switched away from can still come in: not listed.
        games = [self.games[t.key] for t in self._teams if t.key in self.games]
        for state in (State.LIVE, State.FINAL, State.NEXT):
            found = [g for g in games if g.state is state]
            if found:
                # live: the first team in the config; final: the latest; next: the soonest
                if state is State.FINAL:
                    return max(found, key=lambda g: g.ended_at or g.start)
                return found[0] if state is State.LIVE else min(found, key=lambda g: g.start)
        return None

    # ---- the thread ----------------------------------------------------------
    def _run(self) -> None:
        while not self._stop.is_set():
            self.step()
            if self._stop.is_set():
                return
            wait = min((t.due for t in self._teams), default=0) - self._wall()
            self._wake.wait(min(max(wait, 1.0), IDLE_POLL))
            self._wake.clear()

    def step(self) -> None:
        for team in self._teams:
            if self._wall() < team.due:
                continue
            try:
                delay = self._update(team)
                if team.failures:
                    log.info("%s: the feed is back", team.key)
                team.failures = 0
            except Exception as err:             # whatever the feed does, keep going
                team.failures += 1
                log.log(logging.WARNING if team.failures == 1 else logging.DEBUG,
                        "%s: could not read the feed: %r", team.key, err)
                delay = min(LIVE_POLL * 2 ** min(team.failures - 1, 5), IDLE_POLL)
                self._drop_if_lost(team)
            team.due = self._wall() + delay

    def _update(self, team: _Team) -> float:
        """Read what is needed now. Returns the seconds until the next read."""
        now = self._wall()
        old = self.games.get(team.key)
        if old is None or not self._on(old, now):
            games = team.league.schedule(team.name, self._fetch)
            found = self._pick(games, now)
            if found is None:
                self.games = {k: g for k, g in self.games.items() if k != team.key}
                return IDLE_POLL
            if found.state is State.FINAL and old and old.id == found.id:
                found = old                      # it has the details and when it ended
            if not self._on(found, now):
                self._set(team, found)
                until = found.start - EARLY - now if found.state is State.NEXT else IDLE_POLL
                return min(max(until, WAIT_POLL), IDLE_POLL)
            old = found
        game = team.league.live(old, self._fetch, self._wall)
        if game.state is State.FINAL:
            known = self.games.get(team.key)
            if known and known.id == game.id and known.state is State.FINAL:
                ended_at = known.ended_at        # the schedule is slower to say it ended
            else:
                ended_at = self._wall() if old.state is State.LIVE else None
            game = replace(game, ended_at=ended_at)
        self._set(team, game)
        if game.state is State.NEXT and now > game.start + 3600:
            # An hour late: it may have been postponed. The schedule knows.
            self.games = {k: g for k, g in self.games.items() if k != team.key}
        waiting = game.state is State.NEXT and now >= game.start      # any moment now
        return LIVE_POLL if game.state is State.LIVE or waiting else WAIT_POLL

    @staticmethod
    def _on(game: Game, now: float) -> bool:
        """Worth reading the live feed for."""
        return game.state is State.LIVE or (
            game.state is State.NEXT and now >= game.start - EARLY)

    @staticmethod
    def _pick(games: list[Game], now: float) -> Game | None:
        for game in games:
            if game.state is State.LIVE:
                return game
        for game in reversed(games):
            if game.state is State.FINAL and now - game.start < RECENT:
                return game
        return next((g for g in games if g.state is State.NEXT), None)

    def _set(self, team: _Team, game: Game) -> None:
        old = self.games.get(team.key)
        if old is None or old.summary() != game.summary():
            log.info("%s: %s", team.key, game.summary())
        self.games = {**self.games, team.key: game}

    def _drop_if_lost(self, team: _Team) -> None:
        game = self.games.get(team.key)
        if game and game.state is State.LIVE and self._wall() - game.at > LOST:
            log.warning("%s: no data for %d minutes, letting the game go", team.key, LOST // 60)
            self.games = {k: g for k, g in self.games.items() if k != team.key}
