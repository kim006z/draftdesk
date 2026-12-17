"""Tendency aggregation: what a team takes, what it gives up, and how much it wins.

Every number here is computed from the joined dataset and every rate that reaches
the UI carries its sample size, so a coach can see how strong a pattern is before
acting on it. Small samples are shrunk toward the league average instead of being
reported as they are:

* ``comfort`` – how often the team actually ends up with a champion, shrunk
  toward the league pick rate with a prior worth ``COMFORT_PRIOR`` team-games,
* ``edge`` – the team's win-rate delta on that champion, shrunk toward zero with
  a prior worth ``EDGE_PRIOR`` picks,
* ``threat`` – ``comfort * (1 + 2 * edge)``: a champion they get often *and* win
  with. This is the number the ban recommender ranks on.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from .dataset import Game

COMFORT_PRIOR = 6.0
EDGE_PRIOR = 8.0
EARLY_PICK_MAX_SEQUENCE = 9  # the first rotation of picks is 7-9


def wilson_lower(successes: int, trials: int, z: float = 1.96) -> float:
    """Wilson score lower bound; 0.0 when there is nothing to measure."""

    if trials <= 0:
        return 0.0
    phat = successes / trials
    denominator = 1 + z * z / trials
    centre = phat + z * z / (2 * trials)
    spread = z * math.sqrt((phat * (1 - phat) + z * z / (4 * trials)) / trials)
    return max(0.0, (centre - spread) / denominator)


def wilson_interval(successes: int, trials: int, z: float = 1.96) -> tuple[float, float]:
    if trials <= 0:
        return (0.0, 0.0)
    phat = successes / trials
    denominator = 1 + z * z / trials
    centre = phat + z * z / (2 * trials)
    spread = z * math.sqrt((phat * (1 - phat) + z * z / (4 * trials)) / trials)
    return (
        max(0.0, (centre - spread) / denominator),
        min(1.0, (centre + spread) / denominator),
    )


@dataclass
class ChampionLine:
    champion: str
    picks: int = 0
    wins: int = 0
    own_bans: int = 0
    bans_against: int = 0
    early_picks: int = 0
    blue_picks: int = 0
    red_picks: int = 0
    blue_wins: int = 0
    red_wins: int = 0
    per_patch: dict[str, list[int]] = field(default_factory=dict)  # patch -> [picks, wins, own bans, bans against]

    def to_dict(self) -> dict:
        return {
            "c": self.champion,
            "p": self.picks,
            "w": self.wins,
            "b": self.own_bans,
            "d": self.bans_against,
            "e": self.early_picks,
            "bl": self.blue_picks,
            "rd": self.red_picks,
            "bw": self.blue_wins,
            "rw": self.red_wins,
            "pt": self.per_patch,
        }


@dataclass
class TeamProfile:
    team_id: str
    name: str
    games: int = 0
    series: int = 0
    wins: int = 0
    blue_games: int = 0
    blue_wins: int = 0
    red_games: int = 0
    red_wins: int = 0
    events: Counter = field(default_factory=Counter)
    champions: dict[str, ChampionLine] = field(default_factory=dict)
    players: dict[str, Counter] = field(default_factory=dict)

    @property
    def losses(self) -> int:
        return self.games - self.wins

    @property
    def win_rate(self) -> float:
        return self.wins / self.games if self.games else 0.0

    def line(self, champion: str) -> ChampionLine:
        line = self.champions.get(champion)
        if line is None:
            line = ChampionLine(champion=champion)
            self.champions[champion] = line
        return line


@dataclass
class LeagueIndex:
    games: int = 0
    pick_counts: Counter = field(default_factory=Counter)
    pick_wins: Counter = field(default_factory=Counter)
    ban_counts: Counter = field(default_factory=Counter)
    blue_wins: int = 0

    def pick_rate(self, champion: str) -> float:
        # two teams per game, so a champion's league pick rate is picks / games
        return self.pick_counts[champion] / self.games if self.games else 0.0

    def ban_rate(self, champion: str) -> float:
        return self.ban_counts[champion] / self.games if self.games else 0.0

    def win_rate(self, champion: str) -> float | None:
        picks = self.pick_counts[champion]
        return self.pick_wins[champion] / picks if picks else None

    def to_dict(self) -> dict:
        rows = []
        for champion, picks in self.pick_counts.most_common():
            wins = self.pick_wins[champion]
            low, high = wilson_interval(wins, picks)
            rows.append(
                {
                    "c": champion,
                    "p": picks,
                    "w": wins,
                    "b": self.ban_counts[champion],
                    "wr": round(wins / picks, 4) if picks else 0.0,
                    "ci": [round(low, 4), round(high, 4)],
                }
            )
        return {
            "games": self.games,
            "blue_win_rate": round(self.blue_wins / self.games, 4) if self.games else 0.0,
            "champions": rows,
        }


def league_index(games: Iterable[Game]) -> LeagueIndex:
    index = LeagueIndex()
    for game in games:
        index.games += 1
        index.blue_wins += int(game.blue_won)
        for team_id, champion, _ in game.picks:
            index.pick_counts[champion] += 1
            if team_id == game.winner_team_id:
                index.pick_wins[champion] += 1
        for _, champion, _ in game.bans:
            index.ban_counts[champion] += 1
    return index


def build_profiles(games: Iterable[Game], rosters: Iterable[dict] | None = None) -> dict[str, TeamProfile]:
    """Aggregate every team's draft tendencies."""

    profiles: dict[str, TeamProfile] = {}
    seen_series: dict[str, set[str]] = defaultdict(set)

    games = list(games)
    for game in games:
        for team_id, team_name in (
            (game.blue_team_id, game.blue_team),
            (game.red_team_id, game.red_team),
        ):
            profile = profiles.get(team_id)
            if profile is None:
                profile = profiles[team_id] = TeamProfile(team_id=team_id, name=team_name)
            profile.games += 1
            won = team_id == game.winner_team_id
            profile.wins += int(won)
            profile.events[game.event] += 1
            seen_series[team_id].add(game.series_id)
            if game.team_side(team_id) == "blue":
                profile.blue_games += 1
                profile.blue_wins += int(won)
            else:
                profile.red_games += 1
                profile.red_wins += int(won)

        for team_id, champion, sequence in game.picks:
            profile = profiles[team_id]
            line = profile.line(champion)
            line.picks += 1
            line.wins += int(team_id == game.winner_team_id)
            line.early_picks += int(sequence <= EARLY_PICK_MAX_SEQUENCE)
            won = int(team_id == game.winner_team_id)
            if game.team_side(team_id) == "blue":
                line.blue_picks += 1
                line.blue_wins += won
            else:
                line.red_picks += 1
                line.red_wins += won
            bucket = line.per_patch.setdefault(game.patch or "unknown", [0, 0, 0, 0])
            while len(bucket) < 4:
                bucket.append(0)
            bucket[0] += 1
            bucket[1] += won

        patch_key = game.patch or "unknown"
        for team_id, champion, _ in game.bans:
            profile = profiles[team_id]
            line = profile.line(champion)
            line.own_bans += 1
            bucket = line.per_patch.setdefault(patch_key, [0, 0, 0, 0])
            while len(bucket) < 4:
                bucket.append(0)
            bucket[2] += 1
            opponent = game.red_team_id if team_id == game.blue_team_id else game.blue_team_id
            line = profiles[opponent].line(champion)
            line.bans_against += 1
            bucket = line.per_patch.setdefault(patch_key, [0, 0, 0, 0])
            while len(bucket) < 4:
                bucket.append(0)
            bucket[3] += 1

    for team_id, series in seen_series.items():
        profiles[team_id].series = len(series)

    if rosters:
        game_ids = {game.game_id for game in games}
        for row in rosters:
            if row.get("game_id") not in game_ids:
                continue
            profile = profiles.get(row.get("team_id", ""))
            if profile is None:
                continue
            name = row.get("player_name") or ""
            champion = row.get("character_name") or ""
            if not name or not champion:
                continue
            profile.players.setdefault(name, Counter())[champion] += 1

    return profiles


def champion_rows(
    profile: TeamProfile,
    index: LeagueIndex,
    min_picks: int = 1,
) -> list[dict]:
    """Per-champion tendency rows for one team, ordered by threat."""

    baseline = profile.win_rate
    rows = []
    for line in profile.champions.values():
        if line.picks < min_picks and line.bans_against < 2:
            continue
        pick_rate = line.picks / profile.games if profile.games else 0.0
        prior_rate = index.pick_rate(line.champion)
        comfort = (line.picks + COMFORT_PRIOR * prior_rate) / (profile.games + COMFORT_PRIOR)
        expected_wins = line.picks * baseline
        edge = (line.wins - expected_wins) / (line.picks + EDGE_PRIOR)
        threat = comfort * (1 + 2 * edge)
        low, high = wilson_interval(line.wins, line.picks)
        rows.append(
            {
                "champion": line.champion,
                "picks": line.picks,
                "wins": line.wins,
                "pick_rate": round(pick_rate, 4),
                "comfort": round(comfort, 4),
                "edge": round(edge, 4),
                "threat": round(threat, 4),
                "own_bans": line.own_bans,
                "bans_against": line.bans_against,
                "presence": round((line.picks + line.bans_against) / profile.games, 4)
                if profile.games
                else 0.0,
                "early_picks": line.early_picks,
                "blue_picks": line.blue_picks,
                "red_picks": line.red_picks,
                "blue_wins": line.blue_wins,
                "red_wins": line.red_wins,
                "win_ci": [round(low, 4), round(high, 4)],
                "per_patch": line.per_patch,
            }
        )
    rows.sort(key=lambda row: (row["threat"], row["picks"]), reverse=True)
    return rows


def team_payload(profile: TeamProfile, index: LeagueIndex) -> dict:
    rows = champion_rows(profile, index)
    players = [
        {
            "name": name,
            "games": sum(counter.values()),
            "champions": [
                {"c": champion, "n": count}
                for champion, count in counter.most_common(6)
            ],
        }
        for name, counter in sorted(
            profile.players.items(), key=lambda item: -sum(item[1].values())
        )
    ]
    return {
        "id": profile.team_id,
        "name": profile.name,
        "games": profile.games,
        "series": profile.series,
        "wins": profile.wins,
        "losses": profile.losses,
        "win_rate": round(profile.win_rate, 4),
        "blue": {"games": profile.blue_games, "wins": profile.blue_wins},
        "red": {"games": profile.red_games, "wins": profile.red_wins},
        "events": dict(profile.events.most_common()),
        "players": players,
        "champions": rows,
    }
