"""Rolling scouting: what a coach could know about a team on the day of the match.

The static tendencies describe a team across the whole dataset. A coach preparing
for next week cannot use a season average, because champion pools move with each
patch. This module rebuilds the shortlist the way the app would build it live:
only the team's last ``window`` games, scored with the league priors known at that
point in time, then checked against the game that followed.
"""

from __future__ import annotations

from collections import Counter, deque
from typing import Iterable, Sequence

from .dataset import Game


class RollingScout:
    """Incremental per-team scouting state with a fixed game window."""

    def __init__(self, window: int = 30) -> None:
        self.window = window
        self.history: dict[str, deque] = {}
        self.picks: dict[str, Counter] = {}
        self.banned_against: dict[str, Counter] = {}
        self.league_picks: Counter = Counter()
        self.league_games = 0

    def _state(self, team_id: str) -> tuple[deque, Counter, Counter]:
        return (
            self.history.setdefault(team_id, deque()),
            self.picks.setdefault(team_id, Counter()),
            self.banned_against.setdefault(team_id, Counter()),
        )

    def shortlist(self, team_id: str, top: int = 5) -> list[str]:
        """Top comfort champions from the team's window, shrunk to league priors."""

        history, picks, _ = self._state(team_id)
        games = len(history)
        if not games:
            return []
        scored = []
        for champion, count in picks.items():
            prior = self.league_picks[champion] / self.league_games if self.league_games else 0.0
            comfort = (count + 6.0 * prior) / (games + 6.0)
            scored.append((comfort, count, champion))
        scored.sort(reverse=True)
        return [champion for _, _, champion in scored[:top]]

    def ban_shortlist(self, team_id: str, top: int = 5) -> list[str]:
        """Champions opponents keep removing from this team: what they fear."""

        _, _, banned = self._state(team_id)
        return [champion for champion, _ in banned.most_common(top)]

    def observe(self, game: Game) -> None:
        for team_id in (game.blue_team_id, game.red_team_id):
            history, picks, banned = self._state(team_id)
            team_picks = tuple(champion for pick_team, champion, _ in game.picks if pick_team == team_id)
            history.append(team_picks)
            for champion in team_picks:
                picks[champion] += 1
            for ban_team, champion, _ in game.bans:
                if ban_team != team_id:
                    banned[champion] += 1
            if len(history) > self.window:
                dropped = history.popleft()
                for champion in dropped:
                    picks[champion] -= 1
                    if picks[champion] <= 0:
                        del picks[champion]
        for _, champion, _ in game.picks:
            self.league_picks[champion] += 1
        self.league_games += 1


def rolling_metrics(games: Sequence[Game], window: int = 30, top_ns: Sequence[int] = (1, 3, 5)) -> dict:
    """Score the rolling shortlist against the games that followed it."""

    scout = RollingScout(window=window)
    pick_hits = {n: 0 for n in top_ns}
    ban_hits = {n: 0 for n in top_ns}
    considered = 0
    for game in sorted(games, key=lambda g: (g.started_at, g.series_id, g.game_number)):
        for team_id, opponent_id in (
            (game.blue_team_id, game.red_team_id),
            (game.red_team_id, game.blue_team_id),
        ):
            shortlist = scout.shortlist(team_id, top=max(top_ns))
            bans_feared = scout.ban_shortlist(team_id, top=max(top_ns))
            actual_picks = {champion for pick_team, champion, _ in game.picks if pick_team == team_id}
            actual_bans = {champion for ban_team, champion, _ in game.bans if ban_team == opponent_id}
            if shortlist and actual_picks:
                considered += 1
                for n in top_ns:
                    pick_hits[n] += int(bool(actual_picks & set(shortlist[:n])))
            if bans_feared and actual_bans:
                for n in top_ns:
                    ban_hits[n] += int(bool(actual_bans & set(bans_feared[:n])))
        scout.observe(game)

    return {
        "window": window,
        "games": considered,
        "pick_rates": {str(n): round(pick_hits[n] / considered, 4) if considered else 0.0 for n in top_ns},
        "ban_rates": {str(n): round(ban_hits[n] / considered, 4) if considered else 0.0 for n in top_ns},
        "top_ns": list(top_ns),
    }
