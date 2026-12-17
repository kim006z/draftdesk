"""Dataset parsing and tendency aggregation."""

from __future__ import annotations

import json
import pathlib

import pytest

from draftdesk import dataset, grid, tendencies
from conftest import make_game

zstandard = pytest.importorskip("zstandard")


def write_feed(path: pathlib.Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zstandard.open(path, "wt", encoding="utf-8") as handle:
        for line in lines:
            handle.write(json.dumps(line) + "\n")


def draft_event(sequence: int, side_team: str, action: str, champion: str, game_id: str = "g1") -> dict:
    return {
        "type": {"ban": "team-banned-character", "pick": "team-picked-character"}[action],
        "includesFullState": False,
        "actor": {"type": "team", "id": side_team},
        "seriesStateDelta": {
            "games": [
                {
                    "id": game_id,
                    "draftActions": [
                        {
                            "sequenceNumber": sequence,
                            "type": action,
                            "drafter": {"id": side_team, "type": "team"},
                            "draftable": {"id": champion, "type": "character", "name": champion},
                        }
                    ],
                }
            ]
        },
    }


def full_state_event(valid: bool = True) -> dict:
    return {
        "type": "series-ended-game",
        "includesFullState": True,
        "seriesState": {
            "title": {"nameShortened": "lol"},
            "format": "best-of-3",
            "valid": valid,
            "teams": [{"id": "t1", "name": "Team One"}, {"id": "t2", "name": "Team Two"}],
        },
    }


def test_draft_action_parsing():
    event = draft_event(7, "t1", "pick", "Ahri")
    action = grid._draft_action(event)
    assert action.sequence == 7
    assert action.action == "pick"
    assert action.champion == "Ahri"
    assert action.team_id == "t1"


def test_draft_action_ignores_other_events():
    assert grid._draft_action({"type": "player-killed-player"}) is None


def test_draft_action_without_delta_returns_none():
    assert grid._draft_action({"type": "team-picked-character", "seriesStateDelta": {}}) is None


def test_draft_action_without_draft_actions_returns_none():
    event = {"type": "team-banned-character", "seriesStateDelta": {"games": [{"id": "g"}]}}
    assert grid._draft_action(event) is None


def test_read_series_collects_draft_and_meta(tmp_path):
    path = tmp_path / "events_1_grid.jsonl.zst"
    write_feed(path, [
        {"events": [full_state_event()]},
        {"events": [draft_event(1, "t1", "ban", "Ashe")]},
        {"events": [draft_event(7, "t1", "pick", "Ahri")]},
    ])
    result = grid.read_series(path, "1")
    assert result.valid is True
    assert result.teams == {"t1": "Team One", "t2": "Team Two"}
    assert len(result.actions) == 2
    assert [action.champion for action in result.actions] == ["Ashe", "Ahri"]


def test_read_series_deduplicates_repeated_actions(tmp_path):
    path = tmp_path / "events_2_grid.jsonl.zst"
    event = draft_event(1, "t1", "ban", "Ashe")
    write_feed(path, [{"events": [event]}, {"events": [event]}])
    result = grid.read_series(path, "2")
    assert len(result.actions) == 1


def test_read_series_marks_invalid(tmp_path):
    path = tmp_path / "events_3_grid.jsonl.zst"
    write_feed(path, [{"events": [full_state_event(valid=False)]}])
    assert grid.read_series(path, "3").valid is False


def test_game_side_and_winner_helpers():
    game = make_game(blue_won=False)
    assert game.team_side(game.blue_team_id) == "blue"
    assert game.blue_won is False
    assert game.season == "2025"


def test_game_round_trip():
    game = make_game()
    row = json.loads(json.dumps(game.to_row()))
    restored = dataset.Game.from_row(row)
    assert restored.picks == game.picks
    assert restored.bans == game.bans


def test_dataset_write_and_read(tmp_path):
    games = [make_game(0), make_game(1)]
    path = tmp_path / "games.jsonl"
    assert dataset.write_dataset(games, path) == 2
    assert len(dataset.read_dataset(path)) == 2


def test_build_dataset_joins_feed_meta_and_index(tmp_path):
    data_dir = tmp_path / "grid"
    (data_dir / "lol").mkdir(parents=True)
    (data_dir / "meta").mkdir(parents=True)
    (data_dir / "lol" / "series.csv").write_text(
        "series_id,event,stage,scheduled_start,teams,file\n"
        "s1,LCK - Test,Split,2025-01-01T10:00:00Z,Team One vs Team Two,lol/events_s1_grid.jsonl.zst\n",
        encoding="utf-8",
    )

    from conftest import CHAMPIONS, DRAFT_TEMPLATE

    actions = []
    blue_picks = iter(CHAMPIONS[:5])
    red_picks = iter(CHAMPIONS[5:10])
    blue_bans = iter(CHAMPIONS[10:15])
    red_bans = iter(CHAMPIONS[15:20])
    for sequence, side, action in DRAFT_TEMPLATE:
        team = "t1" if side == "blue" else "t2"
        if action == "pick":
            champion = next(blue_picks if side == "blue" else red_picks)
        else:
            champion = next(blue_bans if side == "blue" else red_bans)
        actions.append(draft_event(sequence, team, action, champion))

    write_feed(data_dir / "lol" / "events_s1_grid.jsonl.zst", [{"events": [full_state_event()]}] + [
        {"events": [action]} for action in actions
    ])
    (data_dir / "meta" / "games.csv").write_text(
        "title,series_id,game_id,game_number,map,patch,started_at,finished,winner_team_id,"
        "team1_id,team1_name,team1_side,team1_score,team2_id,team2_name,team2_side,team2_score,session,session_valid\n"
        "lol,s1,g1,1,Summoner's Rift,15.1,2025-01-01T10:10:00Z,True,t1,"
        "t1,Team One,blue,20,t2,Team Two,red,10,1,True\n",
        encoding="utf-8",
    )

    games = dataset.build_dataset(data_dir)
    assert len(games) == 1
    game = games[0]
    assert game.blue_team == "Team One"
    assert game.red_team == "Team Two"
    assert len(game.picks) == 10
    assert len(game.bans) == 10
    assert game.event == "LCK - Test"


def test_build_dataset_skips_invalid_sessions(tmp_path):
    data_dir = tmp_path / "grid"
    (data_dir / "lol").mkdir(parents=True)
    (data_dir / "meta").mkdir(parents=True)
    (data_dir / "lol" / "series.csv").write_text(
        "series_id,event,stage,scheduled_start,teams,file\ns1,LCK,Split,2025-01-01T10:00:00Z,A vs B,x\n",
        encoding="utf-8",
    )
    write_feed(data_dir / "lol" / "events_s1_grid.jsonl.zst", [{"events": [full_state_event()]}])
    (data_dir / "meta" / "games.csv").write_text(
        "title,series_id,game_id,game_number,map,patch,started_at,finished,winner_team_id,"
        "team1_id,team1_name,team1_side,team1_score,team2_id,team2_name,team2_side,team2_score,session,session_valid\n"
        "lol,s1,g1,1,SR,15.1,2025-01-01T10:10:00Z,True,t1,t1,A,blue,20,t2,B,red,10,1,False\n",
        encoding="utf-8",
    )
    assert dataset.build_dataset(data_dir) == []


def test_wilson_interval_bounds():
    low, high = tendencies.wilson_interval(5, 10)
    assert 0 <= low < 0.5 < high <= 1


def test_wilson_interval_with_no_trials():
    assert tendencies.wilson_interval(0, 0) == (0.0, 0.0)


def test_wilson_lower_is_below_point_estimate():
    assert tendencies.wilson_lower(7, 10) < 0.7


def test_league_index_counts_picks_and_bans(games):
    index = tendencies.league_index(games)
    assert index.games == 3
    assert sum(index.pick_counts.values()) == 30
    assert sum(index.ban_counts.values()) == 30


def test_league_index_rates(games):
    index = tendencies.league_index(games)
    assert pytest.approx(index.pick_rate("Aatrox"), rel=1e-6) == index.pick_counts["Aatrox"] / 3


def test_league_index_win_rate(games):
    index = tendencies.league_index(games)
    rate = index.win_rate("Aatrox")
    assert rate is None or 0.0 <= rate <= 1.0


def test_league_index_to_dict_has_champion_rows(games):
    payload = tendencies.league_index(games).to_dict()
    assert payload["games"] == 3
    assert {"c", "p", "w", "b", "wr", "ci"} <= set(payload["champions"][0])


def test_build_profiles_counts_team_games(games):
    profiles = tendencies.build_profiles(games)
    assert profiles["blue-team"].games == 3
    assert profiles["red-team"].games == 3


def test_build_profiles_counts_series(games):
    profiles = tendencies.build_profiles(games)
    assert profiles["blue-team"].series == 3


def test_build_profiles_tracks_wins(games):
    profiles = tendencies.build_profiles(games)
    assert profiles["blue-team"].wins == 2
    assert profiles["red-team"].wins == 1


def test_build_profiles_bans_against_the_opponent(game):
    profiles = tendencies.build_profiles([game])
    # blue banned champions 11-15, so those must show up as "banned against red"
    assert profiles["red-team"].champions["Brand"].bans_against == 1
    assert profiles["blue-team"].champions["Brand"].own_bans == 1


def test_build_profiles_side_splits(game):
    profiles = tendencies.build_profiles([game])
    assert profiles["blue-team"].blue_games == 1
    assert profiles["blue-team"].red_games == 0


def test_champion_rows_sorted_by_threat(game):
    index = tendencies.league_index([game])
    profile = tendencies.build_profiles([game])["blue-team"]
    rows = tendencies.champion_rows(profile, index)
    threats = [row["threat"] for row in rows]
    assert threats == sorted(threats, reverse=True)


def test_champion_rows_carry_sample_sizes(game):
    index = tendencies.league_index([game])
    profile = tendencies.build_profiles([game])["blue-team"]
    row = next(row for row in tendencies.champion_rows(profile, index) if row["picks"] > 0)
    assert row["picks"] == 1
    assert set(row["win_ci"]) == {row["win_ci"][0], row["win_ci"][1]}
    assert 0 <= row["win_ci"][0] <= 1


def test_champion_rows_shrink_tiny_samples(game):
    """A one-pick champion must not out-threat a champion with many picks."""

    games = [make_game(i, series_id=f"s{i}") for i in range(6)]
    index = tendencies.league_index(games)
    profile = tendencies.build_profiles(games)["blue-team"]
    rows = {row["champion"]: row for row in tendencies.champion_rows(profile, index)}
    assert rows["Aatrox"]["picks"] == 6
    assert rows["Aatrox"]["comfort"] >= rows["Aatrox"]["pick_rate"] * 0.5


def test_champion_rows_patch_buckets(game):
    index = tendencies.league_index([game])
    profile = tendencies.build_profiles([game])["blue-team"]
    row = next(row for row in tendencies.champion_rows(profile, index) if row["champion"] == "Aatrox")
    assert row["per_patch"]["15.1"][0] == 1
    assert len(row["per_patch"]["15.1"]) == 4


def test_team_payload_shape(games):
    index = tendencies.league_index(games)
    profile = tendencies.build_profiles(games)["blue-team"]
    payload = tendencies.team_payload(profile, index)
    assert payload["name"] == "Blue-Team"
    assert payload["games"] == 3
    assert payload["blue"]["games"] == 3
    assert "champions" in payload
    assert "players" in payload


def test_profiles_ignore_rosters_from_other_games(games):
    rosters = [{"game_id": "missing", "team_id": "blue-team", "player_name": "Ghost", "character_name": "Ahri"}]
    profiles = tendencies.build_profiles(games, rosters)
    assert profiles["blue-team"].players == {}


def test_profiles_collect_player_pools(game):
    rosters = [{"game_id": game.game_id, "team_id": "blue-team", "player_name": "Faker", "character_name": "Ahri"}]
    profiles = tendencies.build_profiles([game], rosters)
    assert profiles["blue-team"].players["Faker"]["Ahri"] == 1
