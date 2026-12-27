"""The NHL, from the feed behind nhl.com (api-web.nhle.com).

It is free and needs no key, but it is not documented or promised by the NHL, so
any field can be missing. A missing detail keeps its default; a missing score or
team raises, and the tracker tries again later.
"""

from datetime import datetime
from typing import Callable

from . import Game, Side, State

BASE = "https://api-web.nhle.com/v1"
Fetch = Callable[[str], tuple[dict, float]]   # url -> (data, age in seconds)

LIVE = {"LIVE", "CRIT"}                        # CRIT = the last minutes of a close game
FINAL = {"OVER", "FINAL", "OFF"}

# Picked to look right on the bulbs, so not always a team's official shade:
# dark navy or black would not be visible.
COLORS = {
    "ANA": (252, 76, 2), "BOS": (255, 184, 28), "BUF": (0, 70, 255), "CAR": (226, 24, 54),
    "CBJ": (0, 60, 200), "CGY": (230, 30, 20), "CHI": (220, 10, 45), "COL": (140, 20, 60),
    "DAL": (0, 160, 80), "DET": (230, 0, 30), "EDM": (255, 90, 0), "FLA": (220, 10, 45),
    "LAK": (170, 180, 190), "MIN": (0, 140, 70), "MTL": (200, 20, 50), "NJD": (230, 0, 30),
    "NSH": (255, 184, 28), "NYI": (0, 90, 220), "NYR": (0, 60, 230), "OTT": (220, 20, 50),
    "PHI": (250, 80, 0), "PIT": (255, 184, 28), "SEA": (80, 210, 220), "SJS": (0, 150, 160),
    "STL": (0, 70, 220), "TBL": (0, 70, 220), "TOR": (0, 60, 220), "UTA": (100, 180, 235),
    "VAN": (0, 100, 200), "VGK": (255, 170, 20), "WPG": (0, 80, 200), "WSH": (220, 20, 50),
}
WHITE = (200, 200, 200)

NAMES = {
    "ANA": "Anaheim Ducks", "BOS": "Boston Bruins", "BUF": "Buffalo Sabres",
    "CAR": "Carolina Hurricanes", "CBJ": "Columbus Blue Jackets", "CGY": "Calgary Flames",
    "CHI": "Chicago Blackhawks", "COL": "Colorado Avalanche", "DAL": "Dallas Stars",
    "DET": "Detroit Red Wings", "EDM": "Edmonton Oilers", "FLA": "Florida Panthers",
    "LAK": "Los Angeles Kings", "MIN": "Minnesota Wild", "MTL": "Montréal Canadiens",
    "NJD": "New Jersey Devils", "NSH": "Nashville Predators", "NYI": "New York Islanders",
    "NYR": "New York Rangers", "OTT": "Ottawa Senators", "PHI": "Philadelphia Flyers",
    "PIT": "Pittsburgh Penguins", "SEA": "Seattle Kraken", "SJS": "San Jose Sharks",
    "STL": "St. Louis Blues", "TBL": "Tampa Bay Lightning", "TOR": "Toronto Maple Leafs",
    "UTA": "Utah Mammoth", "VAN": "Vancouver Canucks", "VGK": "Vegas Golden Knights",
    "WPG": "Winnipeg Jets", "WSH": "Washington Capitals",
}

# Why play stopped, when it is the kind of stop that lasts. The rest (icing,
# offside, a frozen puck) are over in half a minute.
LONG_STOPS = ("timeout", "video-review", "injury", "chlg")


def _colors(us: str, them: str):
    ours, theirs = COLORS.get(us, WHITE), COLORS.get(them, WHITE)
    if sum(abs(a - b) for a, b in zip(ours, theirs)) < 120:     # two gold teams, say
        theirs = WHITE
    return ours, theirs


def _epoch(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _state(data: dict) -> State:
    state = data["gameState"]
    return State.LIVE if state in LIVE else State.FINAL if state in FINAL else State.NEXT


def _base(data: dict, team: str) -> dict:
    home = data["homeTeam"]["abbrev"] == team
    us, them = (data["homeTeam"], data["awayTeam"]) if home else (data["awayTeam"], data["homeTeam"])
    if us["abbrev"] != team:
        raise ValueError(f"{team} is not in game {data['id']}")
    colors = _colors(team, them["abbrev"])
    return {
        "id": f"nhl-{data['id']}", "state": _state(data), "start": _epoch(data["startTimeUTC"]),
        "home": home,
        "sides": [{"abbrev": t["abbrev"], "color": c, "score": int(t.get("score") or 0),
                   "shots": int(t.get("sog") or 0)} for t, c in zip((us, them), colors)],
    }


def _game(base: dict, **more) -> Game:
    us, them = base.pop("sides")
    return Game(us=Side(**us), them=Side(**them), **base, **more)


def schedule(team: str, fetch: Fetch) -> list[Game]:
    """The team's games around today, oldest first. Postponed games are left out."""
    data, _ = fetch(f"{BASE}/scoreboard/{team}/now")
    games = [_game(_base(g, team)) for day in data.get("gamesByDate", []) for g in day["games"]
             if g.get("gameScheduleState", "OK") == "OK"]
    return sorted(games, key=lambda g: g.start)


def live(game: Game, fetch: Fetch, now: Callable[[], float]) -> Game:
    """The same game with everything the feed knows right now."""
    data, age = fetch(f"{BASE}/gamecenter/{game.id.removeprefix('nhl-')}/play-by-play")
    return parse_live(data, game.us.abbrev, now() - age)


def parse_live(data: dict, team: str, at: float) -> Game:
    base = _base(data, team)
    home = base["home"]
    us_id = data["homeTeam" if home else "awayTeam"]["id"]
    period = data.get("periodDescriptor") or {}
    clock = data.get("clock") or {}

    # Only sent while the sides are uneven. The code's digits are: away goalie,
    # away skaters, home skaters, home goalie. 1451 = the home team is on a power play.
    situation = data.get("situation") or {}
    code = str(situation.get("situationCode", ""))
    if len(code) == 4 and code.isdigit():
        away_goalie, away, home_skaters, home_goalie = (int(c) for c in code)
        ours, theirs = (home_skaters, home_goalie), (away, away_goalie)
        if not home:
            ours, theirs = theirs, ours
        for side, (skaters, goalie) in zip(base["sides"], (ours, theirs)):
            side.update(skaters=skaters, goalie=bool(goalie))
    power_play_left = situation.get("secondsRemaining") if code else None

    plays = data.get("plays", [])
    _count(plays, us_id, base["sides"])
    score = base["sides"][0]["score"]
    clock_running = bool(clock.get("running"))

    return _game(
        base,
        period=int(period.get("number") or 0), period_type=period.get("periodType") or "REG",
        intermission=bool(clock.get("inIntermission")),
        clock=float(clock.get("secondsRemaining") or 0),
        clock_running=clock_running,
        power_play_left=None if power_play_left is None else float(power_play_left),
        scorer=_scorer(data, us_id, "homeScore" if home else "awayScore", score),
        long_stop=not clock_running and _long_stop(plays), at=at)


def _count(plays: list[dict], us_id: int, sides: list[dict]) -> None:
    """Hits, blocks and faceoffs won, counted the way the NHL's own totals are."""
    for side in sides:
        side.update(hits=0, blocks=0, faceoffs=0)
    for play in plays:
        details = play.get("details") or {}
        ours = details.get("eventOwnerTeamId") == us_id
        kind = play.get("typeDescKey")
        if kind == "hit":
            sides[0 if ours else 1]["hits"] += 1
        elif kind == "faceoff":
            sides[0 if ours else 1]["faceoffs"] += 1
        elif kind == "blocked-shot" and details.get("reason") == "blocked":
            sides[1 if ours else 0]["blocks"] += 1      # listed under the team that shot


def _scorer(data: dict, us_id: int, score_key: str, score: int) -> int | None:
    """The sweater number behind our latest goal, once the feed has the details."""
    for play in reversed(data.get("plays", [])):
        details = play.get("details") or {}
        if play.get("typeDescKey") == "goal" and details.get("eventOwnerTeamId") == us_id:
            if details.get(score_key) != score:         # an older goal: the new one is not in yet
                return None
            return next((r.get("sweaterNumber") for r in data.get("rosterSpots", [])
                         if r.get("playerId") == details.get("scoringPlayerId")), None)
    return None


def _long_stop(plays: list[dict]) -> bool:
    for play in reversed(plays):
        if play.get("typeDescKey") == "faceoff":
            return False
        if play.get("typeDescKey") == "stoppage":
            details = play.get("details") or {}
            why = f"{details.get('reason')} {details.get('secondaryReason')}"
            return any(word in why for word in LONG_STOPS)
    return False
