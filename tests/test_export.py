"""Rolling scouting, aggregate export and the CLI."""

from __future__ import annotations

import json
import pathlib

import pytest

from draftdesk import cli, export, scouting, tendencies
from conftest import make_game


def test_rolling_scout_empty_shortlist():
    scout = scouting.RollingScout(window=5)
    assert scout.shortlist("unknown") == []


def test_rolling_scout_counts_picks(games):
    scout = scouting.RollingScout(window=10)
    for game in games:
        scout.observe(game)
    assert "Aatrox" in scout.shortlist("blue-team")


def test_rolling_scout_window_forgets_old_games():
    scout = scouting.RollingScout(window=1)
    first = make_game(0, blue_picks=["Aatrox"] + ["Ahri", "Akali", "Alistar", "Amumu"])
    second = make_game(1, blue_picks=["Anivia"] + ["Ashe", "Azir", "Bard", "Blitzcrank"])
    scout.observe(first)
    assert "Aatrox" in scout.shortlist("blue-team")
    scout.observe(second)
    assert "Aatrox" not in scout.shortlist("blue-team")


def test_rolling_scout_tracks_ban_fears(games):
    scout = scouting.RollingScout(window=10)
    for game in games:
        scout.observe(game)
    assert scout.ban_shortlist("blue-team")


def test_rolling_metrics_shapes(games):
    metrics = scouting.rolling_metrics(games, window=5)
    assert metrics["window"] == 5
    assert set(metrics["pick_rates"]) == {"1", "3", "5"}


def test_rolling_metrics_rate_bounds(games):
    metrics = scouting.rolling_metrics(games, window=5)
    for value in list(metrics["pick_rates"].values()) + list(metrics["ban_rates"].values()):
        assert 0.0 <= value <= 1.0


def test_coverage_summary(games):
    summary = export.coverage(games)
    assert summary["games"] == 3
    assert summary["series"] == 3
    assert summary["teams"] == 2
    assert summary["champions"] == 10
    assert summary["draft_actions"] == 60


def test_coverage_lists_events(games):
    events = export.coverage(games)["events"]
    assert events[0]["name"] == "LCK - Test Split 2025"
    assert events[0]["games"] == 3


def test_series_pool_stats_skips_short_series():
    stats = export.series_pool_stats([make_game(0), make_game(1)])
    assert stats["series"] == 0


def test_series_pool_stats_counts_long_series():
    games = [
        make_game(0, series_id="bo5"),
        make_game(1, series_id="bo5"),
        make_game(2, series_id="bo5"),
        make_game(3, series_id="bo5"),
    ]
    stats = export.series_pool_stats(games)
    assert stats["series"] == 1
    assert 10 <= stats["mean_burned"] <= 50


def test_prior_agreement_without_seasons(games):
    result = export.prior_agreement(games)
    assert result["games"] == 0
    assert result["hit_rate"] == 0.0


def test_prior_agreement_uses_only_prior_season(spread_games):
    result = export.prior_agreement(spread_games)
    assert result["train_games"] == 6
    assert result["test_games"] == 4


def test_pick_hit_rate_structure(spread_games):
    result = export.pick_hit_rate(spread_games)
    assert result["games"] > 0
    for rate in result["rates"].values():
        assert 0.0 <= rate <= 1.0


def test_team_index_payload_has_elo(games):
    profiles = tendencies.build_profiles(games)
    rows = export.team_index_payload(profiles, {"blue-team": 1550.0})
    assert rows[0]["elo"] == 1550.0


def test_export_build_writes_files(games, tmp_path):
    summary = export.build(games, [], tmp_path)
    assert (tmp_path / "overview.json").exists()
    assert (tmp_path / "build-summary.json").exists()
    assert summary["teams"] == 2
    overview = json.loads((tmp_path / "overview.json").read_text(encoding="utf-8"))
    assert overview["coverage"]["games"] == 3
    assert "model" in overview
    assert "teams" in overview


def test_export_writes_one_file_per_team(games, tmp_path):
    export.build(games, [], tmp_path)
    team_files = list((tmp_path / "teams").glob("*.json"))
    assert len(team_files) == 2


def test_export_overview_carries_model_weights(games, tmp_path):
    export.build(games, [], tmp_path)
    overview = json.loads((tmp_path / "overview.json").read_text(encoding="utf-8"))
    assert overview["model"]["coefficients"]["champions"]
    assert "auc" in overview["model"]["combined"]


def test_export_does_not_write_raw_rows(games, tmp_path):
    """Aggregates only: no game rows or picks may leak into the web payload."""

    export.build(games, [], tmp_path)
    text = (tmp_path / "overview.json").read_text(encoding="utf-8")
    assert "game-0" not in text
    assert "started_at" not in text


def test_cli_inspect_prints_games(tmp_path, capsys):
    data_dir = tmp_path / "grid"
    (data_dir / "lol").mkdir(parents=True)
    (data_dir / "meta").mkdir(parents=True)
    (data_dir / "lol" / "series.csv").write_text("series_id,event,stage\n", encoding="utf-8")
    (data_dir / "meta" / "games.csv").write_text("game_id\n", encoding="utf-8")
    code = cli.main(["inspect", "--data-dir", str(data_dir), "--limit", "1"])
    assert code == 0
    assert "games read" in capsys.readouterr().out


def test_cli_build_requires_data_dir(tmp_path, capsys):
    code = cli.main(["build", "--data-dir", str(tmp_path / "missing"), "--out", str(tmp_path / "out")])
    assert code == 2
    assert "no GRID data" in capsys.readouterr().err


def test_cli_build_runs_end_to_end(tmp_path):
    from conftest import CHAMPIONS, DRAFT_TEMPLATE
    import json as jsonlib

    zstandard = pytest.importorskip("zstandard")
    data_dir = tmp_path / "grid"
    (data_dir / "lol").mkdir(parents=True)
    (data_dir / "meta").mkdir(parents=True)
    (data_dir / "lol" / "series.csv").write_text(
        "series_id,event,stage,scheduled_start,teams,file\ns1,LCK,Split,2025-01-01T10:00:00Z,A vs B,x\n",
        encoding="utf-8",
    )
    events = [{
        "type": "series-ended-game",
        "includesFullState": True,
        "seriesState": {
            "title": {"nameShortened": "lol"},
            "valid": True,
            "teams": [{"id": "t1", "name": "Team One"}, {"id": "t2", "name": "Team Two"}],
        },
    }]
    blue_picks = iter(CHAMPIONS[:5]); red_picks = iter(CHAMPIONS[5:10])
    blue_bans = iter(CHAMPIONS[10:15]); red_bans = iter(CHAMPIONS[15:20])
    for sequence, side, action in DRAFT_TEMPLATE:
        team = "t1" if side == "blue" else "t2"
        champion = (next(blue_picks) if side == "blue" else next(red_picks)) if action == "pick" else (next(blue_bans) if side == "blue" else next(red_bans))
        events.append({
            "type": f"team-{action}ed-character",
            "actor": {"type": "team", "id": team},
            "seriesStateDelta": {"games": [{"id": "g1", "draftActions": [{
                "sequenceNumber": sequence, "type": action,
                "drafter": {"id": team, "type": "team"},
                "draftable": {"id": champion, "type": "character", "name": champion},
            }]}]},
        })
    with zstandard.open(data_dir / "lol" / "events_s1_grid.jsonl.zst", "wt", encoding="utf-8") as handle:
        for event in events:
            handle.write(jsonlib.dumps({"events": [event]}) + "\n")
    (data_dir / "meta" / "games.csv").write_text(
        "title,series_id,game_id,game_number,map,patch,started_at,finished,winner_team_id,"
        "team1_id,team1_name,team1_side,team1_score,team2_id,team2_name,team2_side,team2_score,session,session_valid\n"
        "lol,s1,g1,1,SR,15.1,2025-01-01T10:10:00Z,True,t1,t1,Team One,blue,20,t2,Team Two,red,10,1,True\n",
        encoding="utf-8",
    )
    (data_dir / "meta" / "rosters.csv").write_text("game_id,team_id,player_name,character_name\n", encoding="utf-8")

    code = cli.main([
        "build", "--data-dir", str(data_dir),
        "--dataset", str(tmp_path / "build" / "games.jsonl"),
        "--out", str(tmp_path / "web"),
    ])
    assert code == 0
    assert (tmp_path / "web" / "overview.json").exists()
    assert (tmp_path / "build" / "games.jsonl").exists()
