"""Build the static JSON the DraftDesk web app reads.

Only aggregates leave this step: rates, counts, ratings and model coefficients.
No per-game rows and no raw events are written to ``web/``, because the GRID data
is licensed for the hackathon only and must not be redistributed.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
from collections import Counter, defaultdict
from typing import Iterable, Mapping, Sequence

from . import model, scouting, tendencies
from .dataset import Game


def write_json(path: pathlib.Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def coverage(games: Sequence[Game]) -> dict:
    events = Counter(game.event for game in games)
    series = {game.series_id for game in games}
    teams = {game.blue_team_id for game in games} | {game.red_team_id for game in games}
    champions = {champion for game in games for _, champion, _ in game.picks}
    patches = sorted({game.patch for game in games if game.patch})
    return {
        "series": len(series),
        "games": len(games),
        "teams": len(teams),
        "champions": len(champions),
        "patches": len(patches),
        "patch_list": patches,
        "seasons": dict(sorted(Counter(game.season for game in games).items())),
        "date_from": min((game.started_at for game in games), default=""),
        "date_to": max((game.started_at for game in games), default=""),
        "events": [
            {"name": name, "games": count}
            for name, count in sorted(events.items(), key=lambda item: -item[1])
        ],
        "draft_actions": sum(len(game.picks) + len(game.bans) for game in games),
        "blue_win_rate": round(sum(game.blue_won for game in games) / len(games), 4) if games else 0.0,
    }


def series_pool_stats(games: Sequence[Game]) -> dict:
    """How many champions Fearless actually burns in long series."""

    by_series: dict[str, list[Game]] = defaultdict(list)
    for game in games:
        by_series[game.series_id].append(game)
    burned = []
    for series_games in by_series.values():
        if len(series_games) < 4:
            continue
        used: set[str] = set()
        for game in sorted(series_games, key=lambda g: g.game_number):
            for _, champion, _ in game.picks:
                used.add(champion)
        burned.append(len(used))
    if not burned:
        return {"series": 0, "mean_burned": 0.0, "max_burned": 0}
    return {
        "series": len(burned),
        "mean_burned": round(sum(burned) / len(burned), 1),
        "max_burned": max(burned),
        "min_burned": min(burned),
    }


def prior_agreement(games: Sequence[Game], top_n: int = 3) -> dict:
    """Did pro coaches already ban what our threat ranking flags?

    Team tendencies come only from the 2025 season; the check runs on 2026 games
    the ranking never saw. For each 2026 game we rank the opponent's threat pool
    from prior data and ask whether at least one of the top-N suggestions was a
    champion that opponent actually spent a ban on.
    """

    train = [game for game in games if game.season == "2025"]
    test = [game for game in games if game.season != "2025"]
    if not train or not test:
        return {"games": 0, "hit_rate": 0.0, "top_n": top_n}

    train_index = tendencies.league_index(train)
    profiles = tendencies.build_profiles(train)
    ranks = {}
    for team_id, profile in profiles.items():
        rows = tendencies.champion_rows(profile, train_index)
        ranks[team_id] = [row["champion"] for row in rows[:top_n]]

    hits = 0
    considered = 0
    for game in test:
        for team_id, opponent_id in (
            (game.blue_team_id, game.red_team_id),
            (game.red_team_id, game.blue_team_id),
        ):
            suggestion = ranks.get(team_id)
            if not suggestion:
                continue
            actual = {champion for ban_team, champion, _ in game.bans if ban_team == opponent_id}
            if not actual:
                continue
            considered += 1
            hits += int(bool(actual & set(suggestion)))
    return {
        "games": considered,
        "hits": hits,
        "hit_rate": round(hits / considered, 4) if considered else 0.0,
        "top_n": top_n,
        "train_games": len(train),
        "test_games": len(test),
    }


def pick_hit_rate(games: Sequence[Game], top_ns: Sequence[int] = (1, 3, 5)) -> dict:
    """Does the tendency model put the opponent's actual pick in its shortlist?

    Tendencies are learned on 2025 only and tested on 2026 games, so the answer is
    a forward test of the scouting, not a fit to the games being scored.
    """

    train = [game for game in games if game.season == "2025"]
    test = [game for game in games if game.season != "2025"]
    if not train or not test:
        return {"games": 0, "hits": {str(n): 0 for n in top_ns}, "rates": {str(n): 0.0 for n in top_ns}}

    train_index = tendencies.league_index(train)
    profiles = tendencies.build_profiles(train)
    ranked = {
        team_id: [row["champion"] for row in tendencies.champion_rows(profile, train_index)]
        for team_id, profile in profiles.items()
    }

    hits = {n: 0 for n in top_ns}
    considered = 0
    for game in test:
        for team_id in (game.blue_team_id, game.red_team_id):
            shortlist = ranked.get(team_id)
            actual = {champion for pick_team, champion, _ in game.picks if pick_team == team_id}
            if not shortlist or not actual:
                continue
            considered += 1
            for n in top_ns:
                hits[n] += int(bool(actual & set(shortlist[:n])))
    return {
        "games": considered,
        "train_games": len(train),
        "test_games": len(test),
        "top_ns": list(top_ns),
        "hits": {str(n): hits[n] for n in top_ns},
        "rates": {str(n): round(hits[n] / considered, 4) if considered else 0.0 for n in top_ns},
    }


def team_index_payload(profiles: Mapping[str, tendencies.TeamProfile], elo: Mapping[str, float]) -> list[dict]:
    rows = []
    for profile in profiles.values():
        rows.append(
            {
                "id": profile.team_id,
                "name": profile.name,
                "games": profile.games,
                "series": profile.series,
                "win_rate": round(profile.win_rate, 4),
                "elo": elo.get(profile.team_id, model.ELO_START),
                "events": list(profile.events)[:4],
            }
        )
    rows.sort(key=lambda row: (-row["games"], row["name"]))
    return rows


def build(
    games: Sequence[Game],
    rosters: Iterable[dict] | None,
    out_dir: pathlib.Path,
    generated_at: dt.datetime | None = None,
) -> dict:
    games = list(games)
    index = tendencies.league_index(games)
    profiles = tendencies.build_profiles(games, rosters)
    elo_history = model.compute_elo(games)
    elo = model.final_elo(games)
    report = model.forward_report(games)
    app_model = model.fit(games, elo=elo_history)

    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(out_dir / "overview.json", {
        "generated_at": (generated_at or dt.datetime.now(dt.timezone.utc)).isoformat(timespec="seconds"),
        "coverage": coverage(games),
        "league": index.to_dict(),
        "model": {
            **report,
            "coefficients": app_model.to_dict(),
            "l2": model.DRAFT_L2,
        },
        "series_pools": series_pool_stats(games),
        "agreement": prior_agreement(games),
        "pick_hits": pick_hit_rate(games),
        "rolling": scouting.rolling_metrics(games, window=30),
        "teams": team_index_payload(profiles, elo),
    })

    teams_dir = out_dir / "teams"
    for profile in profiles.values():
        write_json(teams_dir / f"{profile.team_id}.json", tendencies.team_payload(profile, index))

    summary = {
        "teams": len(profiles),
        "games": len(games),
        "champions": len(index.pick_counts),
        "holdout_auc": report["combined"]["auc"],
        "form_auc": report["form_only"]["auc"],
        "draft_auc": report["draft_only"]["auc"],
        "agreement": prior_agreement(games)["hit_rate"],
    }
    write_json(out_dir / "build-summary.json", summary)
    return summary
