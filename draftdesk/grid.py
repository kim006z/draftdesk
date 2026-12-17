"""Reading the GRID League of Legends data drop for Sky's The Limit 2026.

The drop is one zstd-compressed JSON Lines file per series. Each line is an
envelope that holds one or more events. Draft events (``team-banned-character``
and ``team-picked-character``) carry the draft action itself in
``seriesStateDelta``, which is what this module extracts.

Nothing in this module writes data to disk; the caller decides where derived
data goes. The data itself is licensed for the hackathon only and must never be
committed to a project repository.
"""

from __future__ import annotations

import csv
import json
import pathlib
from dataclasses import dataclass, field
from typing import Iterable, Iterator

DRAFT_EVENT_TYPES = frozenset({"team-banned-character", "team-picked-character"})


def open_feed(path: pathlib.Path):
    """Open a GRID ``.jsonl.zst`` feed as a text stream.

    Python 3.14 ships zstandard in the standard library; older interpreters use
    the ``zstandard`` package. Both expose the same streaming ``open``.
    """

    try:  # Python 3.14+
        from compression import zstd  # type: ignore[import-not-found]

        return zstd.open(path, "rt", encoding="utf-8")
    except ImportError:
        import zstandard

        return zstandard.open(path, "rt", encoding="utf-8")


@dataclass(frozen=True)
class DraftAction:
    game_id: str
    sequence: int
    action: str  # "pick" or "ban"
    team_id: str
    champion: str


@dataclass
class SeriesResult:
    series_id: str
    teams: dict[str, str]
    format: str
    valid: bool
    actions: list[DraftAction] = field(default_factory=list)


def _draft_action(event: dict) -> DraftAction | None:
    """Pull the draft action out of one GRID event, or return None."""

    if event.get("type") not in DRAFT_EVENT_TYPES:
        return None
    delta = event.get("seriesStateDelta") or {}
    games = delta.get("games") or []
    if not games:
        return None
    game = games[0]
    actions = game.get("draftActions") or []
    if not actions:
        return None
    action = actions[0]
    champion = (action.get("draftable") or {}).get("name")
    team_id = (action.get("drafter") or {}).get("id")
    sequence = action.get("sequenceNumber")
    if champion is None or team_id is None or sequence is None:
        return None
    return DraftAction(
        game_id=str(game.get("id")),
        sequence=int(sequence),
        action=str(action.get("type")),
        team_id=str(team_id),
        champion=str(champion),
    )


def read_series(path: pathlib.Path, series_id: str) -> SeriesResult:
    """Read one series feed and return its teams, format, validity and draft."""

    teams: dict[str, str] = {}
    fmt = ""
    valid = False
    actions: dict[tuple[str, int], DraftAction] = {}

    with open_feed(path) as feed:
        for line in feed:
            line = line.strip()
            if not line:
                continue
            envelope = json.loads(line)
            for event in envelope.get("events", ()):
                action = _draft_action(event)
                if action is not None:
                    actions[(action.game_id, action.sequence)] = action
                state = event.get("seriesState")
                if event.get("includesFullState") and state:
                    title = state.get("title") or {}
                    if isinstance(title, dict) and title.get("nameShortened"):
                        fmt = title["nameShortened"]
                    valid = bool(state.get("valid"))
                    for team in state.get("teams") or ():
                        if team.get("id") is not None and team.get("name"):
                            teams[str(team["id"])] = team["name"]

    return SeriesResult(
        series_id=series_id,
        teams=teams,
        format=fmt,
        valid=valid,
        actions=sorted(actions.values(), key=lambda a: (a.game_id, a.sequence)),
    )


def read_index(data_dir: pathlib.Path) -> list[dict]:
    """Read ``lol/series.csv``: one row per series with event, date and teams."""

    index_path = data_dir / "lol" / "series.csv"
    with index_path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_meta_games(data_dir: pathlib.Path) -> list[dict]:
    """Read ``meta/games.csv``: one row per game with sides, patch and winner."""

    with (data_dir / "meta" / "games.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_meta_rosters(data_dir: pathlib.Path) -> list[dict]:
    """Read ``meta/rosters.csv``: one row per player, team and champion in a game."""

    with (data_dir / "meta" / "rosters.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def iter_feeds(data_dir: pathlib.Path) -> Iterator[tuple[str, pathlib.Path]]:
    """Yield ``(series_id, path)`` for every downloaded ``lol`` feed."""

    for path in sorted((data_dir / "lol").glob("events_*_grid.jsonl.zst")):
        series_id = path.name.removeprefix("events_").removesuffix("_grid.jsonl.zst")
        yield series_id, path


def series_ids(data_dir: pathlib.Path) -> Iterable[str]:
    return (series_id for series_id, _ in iter_feeds(data_dir))
