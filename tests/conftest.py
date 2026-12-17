"""Shared fixtures: synthetic drafts that mirror the real GRID shape."""

from __future__ import annotations

import sys
import pathlib

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from draftdesk.dataset import Game  # noqa: E402
from draftdesk.fearless import DRAFT_TEMPLATE  # noqa: E402

BLUE_ID = "blue-team"
RED_ID = "red-team"

CHAMPIONS = [
    "Aatrox", "Ahri", "Akali", "Alistar", "Amumu", "Anivia", "Ashe", "Azir",
    "Bard", "Blitzcrank", "Brand", "Braum", "Caitlyn", "Camille", "Cassiopeia",
    "Corki", "Darius", "Diana", "Draven", "Ekko",
]


def make_game(
    index: int = 0,
    blue_id: str = BLUE_ID,
    red_id: str = RED_ID,
    blue_won: bool = True,
    blue_picks: list[str] | None = None,
    red_picks: list[str] | None = None,
    blue_bans: list[str] | None = None,
    red_bans: list[str] | None = None,
    season: str = "2025",
    patch: str = "15.1",
    series_id: str | None = None,
) -> Game:
    """A valid 20-action draft, with champions assigned by the real draft order."""

    blue_picks = blue_picks or CHAMPIONS[:5]
    red_picks = red_picks or CHAMPIONS[5:10]
    blue_bans = blue_bans or CHAMPIONS[10:15]
    red_bans = red_bans or CHAMPIONS[15:20]

    picks = []
    bans = []
    blue_pick_iter = iter(blue_picks)
    red_pick_iter = iter(red_picks)
    blue_ban_iter = iter(blue_bans)
    red_ban_iter = iter(red_bans)
    for sequence, side, action in DRAFT_TEMPLATE:
        team_id = blue_id if side == "blue" else red_id
        if action == "pick":
            champion = next(blue_pick_iter if side == "blue" else red_pick_iter)
            picks.append((team_id, champion, sequence))
        else:
            champion = next(blue_ban_iter if side == "blue" else red_ban_iter)
            bans.append((team_id, champion, sequence))

    return Game(
        series_id=series_id or f"series-{index}",
        game_id=f"game-{index}",
        game_number=1,
        event="LCK - Test Split 2025",
        stage="Groups",
        started_at=f"{season}-01-{index % 27 + 1:02d}T10:00:00Z",
        patch=patch,
        blue_team_id=blue_id,
        blue_team=blue_id.title(),
        red_team_id=red_id,
        red_team=red_id.title(),
        winner_team_id=blue_id if blue_won else red_id,
        bans=bans,
        picks=picks,
    )


@pytest.fixture
def game() -> Game:
    return make_game()


@pytest.fixture
def games() -> list[Game]:
    """A small league where the blue side wins two out of three games."""

    return [
        make_game(0, blue_won=True),
        make_game(1, blue_won=False, series_id="series-1"),
        make_game(2, blue_won=True, series_id="series-2"),
    ]


@pytest.fixture
def spread_games() -> list[Game]:
    """Ten games across two seasons with varied champion usage."""

    rows = []
    for i in range(10):
        blue = [CHAMPIONS[i % 10], CHAMPIONS[(i + 1) % 20], CHAMPIONS[2], CHAMPIONS[3], CHAMPIONS[4]]
        red = [CHAMPIONS[5], CHAMPIONS[6], CHAMPIONS[7], CHAMPIONS[8], CHAMPIONS[9]]
        rows.append(
            make_game(
                i,
                blue_won=i % 3 != 0,
                blue_picks=blue,
                red_picks=red,
                season="2025" if i < 6 else "2026",
                patch="15.1" if i < 6 else "16.1",
            )
        )
    return rows
