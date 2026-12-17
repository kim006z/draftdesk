"""Join GRID draft events with the metadata tables into one game-level dataset.

The join is intentionally conservative:

* a game is kept only when GRID marks its session valid in ``meta/games.csv``
  and the series itself ended valid in the feed,
* a game is kept only when it holds a full draft (10 picks and 10 bans),
* sides come from the feed (which team drafted on blue), not from ``meta``.

The dataset is written to ``build/`` which is git-ignored: it contains licensed
hackathon data and must not be committed.
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, field
from typing import Iterable

from . import grid


@dataclass
class Game:
    series_id: str
    game_id: str
    game_number: int
    event: str
    stage: str
    started_at: str
    patch: str
    blue_team_id: str
    blue_team: str
    red_team_id: str
    red_team: str
    winner_team_id: str
    bans: list[tuple[str, str, int]] = field(default_factory=list)  # team, champion, seq
    picks: list[tuple[str, str, int]] = field(default_factory=list)

    @property
    def season(self) -> str:
        return self.started_at[:4]

    @property
    def blue_won(self) -> bool:
        return self.winner_team_id == self.blue_team_id

    def team_side(self, team_id: str) -> str:
        return "blue" if team_id == self.blue_team_id else "red"

    def to_row(self) -> dict:
        return {
            "series_id": self.series_id,
            "game_id": self.game_id,
            "game_number": self.game_number,
            "event": self.event,
            "stage": self.stage,
            "started_at": self.started_at,
            "patch": self.patch,
            "blue_team_id": self.blue_team_id,
            "blue_team": self.blue_team,
            "red_team_id": self.red_team_id,
            "red_team": self.red_team,
            "winner_team_id": self.winner_team_id,
            "bans": self.bans,
            "picks": self.picks,
        }

    @classmethod
    def from_row(cls, row: dict) -> "Game":
        row = dict(row)
        row["bans"] = [tuple(item) for item in row["bans"]]
        row["picks"] = [tuple(item) for item in row["picks"]]
        return cls(**row)


def _index_by_game(index_rows: Iterable[dict]) -> dict[str, dict]:
    return {row["series_id"]: row for row in index_rows}


def build_dataset(data_dir: pathlib.Path, limit: int | None = None) -> list[Game]:
    """Read every feed under ``data_dir/lol`` and return the joined games."""

    index = _index_by_game(grid.read_index(data_dir))
    meta_rows = grid.read_meta_games(data_dir)
    meta_by_game = {row["game_id"]: row for row in meta_rows}

    games: list[Game] = []
    feeds = list(grid.iter_feeds(data_dir))
    if limit is not None:
        feeds = feeds[:limit]

    for series_id, path in feeds:
        series_meta = index.get(series_id, {})
        result = grid.read_series(path, series_id)
        if not result.valid:
            continue
        by_game: dict[str, list[grid.DraftAction]] = {}
        for action in result.actions:
            by_game.setdefault(action.game_id, []).append(action)

        for game_id, actions in by_game.items():
            meta = meta_by_game.get(game_id)
            if meta is None or meta.get("session_valid") != "True":
                continue
            picks = [a for a in actions if a.action == "pick"]
            bans = [a for a in actions if a.action == "ban"]
            if len(picks) != 10 or len(bans) != 10:
                continue
            blue = _blue_team(actions)
            if blue is None:
                continue
            red_id = next(
                (tid for tid in result.teams if tid != blue[0]), meta["team2_id"]
            )
            games.append(
                Game(
                    series_id=series_id,
                    game_id=game_id,
                    game_number=int(meta.get("game_number") or 0),
                    event=series_meta.get("event") or "",
                    stage=series_meta.get("stage") or "",
                    started_at=meta.get("started_at") or series_meta.get("scheduled_start") or "",
                    patch=meta.get("patch") or "",
                    blue_team_id=blue[0],
                    blue_team=result.teams.get(blue[0], meta.get("team1_name") or blue[0]),
                    red_team_id=str(red_id),
                    red_team=result.teams.get(str(red_id), meta.get("team2_name") or ""),
                    winner_team_id=meta.get("winner_team_id") or "",
                    bans=[(b.team_id, b.champion, b.sequence) for b in bans],
                    picks=[(p.team_id, p.champion, p.sequence) for p in picks],
                )
            )

    games.sort(key=lambda g: (g.started_at, g.series_id, g.game_number))
    return games


def _blue_team(actions: list[grid.DraftAction]) -> tuple[str, str] | None:
    """A team that took draft action #1 is the blue side in that game."""

    first = min(actions, key=lambda a: a.sequence)
    return first.team_id, ""


def write_dataset(games: Iterable[Game], path: pathlib.Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for game in games:
            handle.write(json.dumps(game.to_row(), ensure_ascii=False) + "\n")
            count += 1
    return count


def read_dataset(path: pathlib.Path) -> list[Game]:
    with path.open(encoding="utf-8") as handle:
        return [Game.from_row(json.loads(line)) for line in handle if line.strip()]
