"""Fearless Draft rules, champion-pool bookkeeping and recommendation scoring.

League of Legends' Fearless Draft means a champion a team has already used in the
series cannot be picked again in a later game of that series. For a best-of-five
that turns the series into a shrinking-pool problem: by game four, up to 40
champions can be gone before anyone picks. Coaches therefore need two things a
spreadsheet cannot give them quickly:

* the current game's legal pool, and what each team loses in the *next* games,
* a ranked ban list that accounts for the opponent's comfort, not just the meta.

The functions here are pure: they take champion pools as ``{champion: comfort}``
dictionaries and a ``weight`` lookup so they can be tested and reused in the
browser without any data dependency.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping, Sequence

#: The competitive draft order, verified against every GRID draft in the dataset:
#: ban 1-6 alternate B/R, picks 7-12 are B-R-R-B-B-R, bans 13-16 are R-B-R-B,
#: picks 17-20 are R-B-B-R.
DRAFT_TEMPLATE: tuple[tuple[int, str, str], ...] = (
    (1, "blue", "ban"),
    (2, "red", "ban"),
    (3, "blue", "ban"),
    (4, "red", "ban"),
    (5, "blue", "ban"),
    (6, "red", "ban"),
    (7, "blue", "pick"),
    (8, "red", "pick"),
    (9, "red", "pick"),
    (10, "blue", "pick"),
    (11, "blue", "pick"),
    (12, "red", "pick"),
    (13, "red", "ban"),
    (14, "blue", "ban"),
    (15, "red", "ban"),
    (16, "blue", "ban"),
    (17, "red", "pick"),
    (18, "blue", "pick"),
    (19, "blue", "pick"),
    (20, "red", "pick"),
)

FEARLESS_GAME_COUNT = 5


def step(sequence: int) -> tuple[str, str]:
    """``(side, action)`` for a 1-based draft sequence number."""

    return DRAFT_TEMPLATE[sequence - 1][1], DRAFT_TEMPLATE[sequence - 1][2]


def step_owner(sequence: int, our_side: str) -> str:
    """Which side of the room acts on this step, seen from our chair."""

    side, _ = step(sequence)
    return "us" if side == our_side else "them"


@dataclass
class SeriesState:
    """One best-of-N series, tracked game by game."""

    our_side_of_game: list[str] = field(default_factory=list)  # e.g. ["blue", "red", "blue"]
    used_by_us: dict[int, list[str]] = field(default_factory=dict)
    used_by_them: dict[int, list[str]] = field(default_factory=dict)

    @property
    def games_played(self) -> int:
        return len(self.our_side_of_game)

    def burned(self) -> set[str]:
        """Champions unavailable in the next game because of Fearless."""

        return {champion for game in self.used_by_us for champion in self.used_by_us[game]} | {
            champion for game in self.used_by_them for champion in self.used_by_them[game]
        }

    def record_game(self, game_number: int, our_picks: Sequence[str], their_picks: Sequence[str]) -> None:
        self.used_by_us[game_number] = list(our_picks)
        self.used_by_them[game_number] = list(their_picks)

    def pool_remaining(self, champions: Iterable[str]) -> list[str]:
        burned = self.burned()
        return [champion for champion in champions if champion not in burned]


def legal_pool(
    champions: Iterable[str],
    banned: Iterable[str] = (),
    picked: Iterable[str] = (),
    burned: Iterable[str] = (),
) -> list[str]:
    blocked = set(banned) | set(picked) | set(burned)
    return [champion for champion in champions if champion not in blocked]


def choice_distribution(
    pool: Mapping[str, float],
    available: Iterable[str],
    temperature: float = 0.35,
) -> dict[str, float]:
    """Turn comfort scores over the legal pool into a probability distribution.

    Comfort is a rate (0-1); ``temperature`` flattens it so the opponent is not
    modelled as a machine that always takes its most-played champion. The result
    sums to 1 over the legal champions that appear in ``pool``. Champions the
    opponent has never played get a floor, because pro teams do surprise-pick.
    """

    legal = [champion for champion in available if champion in pool]
    if not legal:
        return {}
    scores = {champion: max(float(pool[champion]), 0.0) ** (1.0 / max(temperature, 1e-6)) for champion in legal}
    floor = min(scores.values()) * 0.05 if scores else 0.0
    total = sum(scores.values()) + floor * len(scores)
    if total <= 0:
        uniform = 1.0 / len(legal)
        return {champion: uniform for champion in legal}
    return {champion: (scores[champion] + floor) / total for champion in legal}


def expected_weight(
    distribution: Mapping[str, float],
    weight: Callable[[str], float],
) -> float:
    """Expected champion value of a pool: ``sum(p * w)``."""

    return sum(probability * weight(champion) for champion, probability in distribution.items())


def ban_impact(
    pool: Mapping[str, float],
    available: Iterable[str],
    weight: Callable[[str], float],
    champion: str,
    temperature: float = 0.35,
) -> dict:
    """What the opponent loses when ``champion`` becomes unavailable to them.

    The number that matters to a coach is not the raw weight but how much of the
    opponent's expected draft value disappears, and what they take instead.
    """

    available = list(available)
    before = choice_distribution(pool, available, temperature)
    after = choice_distribution(pool, [c for c in available if c != champion], temperature)
    value_before = expected_weight(before, weight)
    value_after = expected_weight(after, weight)
    replacement = max(
        ((c, p) for c, p in after.items() if c != champion),
        key=lambda item: item[1],
        default=("", 0.0),
    )
    return {
        "champion": champion,
        "their_pick_probability": round(before.get(champion, 0.0), 4),
        "value_before": round(value_before, 4),
        "value_after": round(value_after, 4),
        "drop": round(value_before - value_after, 4),
        "replacement": replacement[0],
        "replacement_probability": round(replacement[1], 4),
    }


def rank_bans(
    pool: Mapping[str, float],
    available: Iterable[str],
    weight: Callable[[str], float],
    champion_weight: Mapping[str, float] | None = None,
    top: int = 5,
    temperature: float = 0.35,
) -> list[dict]:
    """Rank the legal bans by how much of the opponent's expected value they remove.

    ``weight`` scores a champion for the opponent (their threat); when
    ``champion_weight`` is given the ranking is reported with the raw model value
    as well so the UI can show both "they love it" and "it is strong".
    """

    available = list(available)
    rows = []
    for champion in available:
        impact = ban_impact(pool, available, weight, champion, temperature)
        if champion_weight is not None:
            impact["model_weight"] = round(float(champion_weight.get(champion, 0.0)), 4)
        rows.append(impact)
    rows.sort(key=lambda row: (row["drop"], row["their_pick_probability"]), reverse=True)
    return rows[:top]


def rank_picks(
    pool: Mapping[str, float],
    available: Iterable[str],
    weight: Callable[[str], float],
    top: int = 8,
    temperature: float = 0.35,
) -> list[dict]:
    """Our own best available picks: expected value times the chance we get them."""

    distribution = choice_distribution(pool, available, temperature)
    rows = [
        {
            "champion": champion,
            "our_pick_probability": round(probability, 4),
            "value": round(float(weight(champion)), 4),
            "score": round(probability * max(float(weight(champion)), 0.0), 5),
        }
        for champion, probability in distribution.items()
    ]
    rows.sort(key=lambda row: row["score"], reverse=True)
    return rows[:top]


def comfort_remaining(
    pool: Mapping[str, float],
    burned: Iterable[str],
    top: int = 20,
) -> dict:
    """How much of a team's top-N comfort survives Fearless going into a game."""

    burned = set(burned)
    ranked = sorted(pool.items(), key=lambda item: item[1], reverse=True)[:top]
    if not ranked:
        return {"top": top, "total": 0, "remaining": 0, "share": 0.0, "burned": []}
    still_there = [(champion, score) for champion, score in ranked if champion not in burned]
    total_score = sum(score for _, score in ranked)
    remaining_score = sum(score for _, score in still_there)
    return {
        "top": top,
        "total": len(ranked),
        "remaining": len(still_there),
        "score_share": round(remaining_score / total_score, 4) if total_score else 0.0,
        "burned": [champion for champion, _ in ranked if champion in burned],
        "still_there": [champion for champion, _ in still_there],
    }


def series_projection(
    our_pool: Mapping[str, float],
    their_pool: Mapping[str, float],
    games: int = FEARLESS_GAME_COUNT,
) -> list[dict]:
    """Where each side's comfort stands in games 1..N if both pick by comfort.

    A deliberately simple forward model: each game both sides take their best
    remaining comfort champion until ten are gone, then those ten are burned.
    It is not a prediction of the opponent's draft; it is a way to show how fast a
    Fearless series eats a champion pool.
    """

    our_left = dict(our_pool)
    their_left = dict(their_pool)
    projection = []
    for game_number in range(1, games + 1):
        our_best = sorted(our_left.items(), key=lambda item: item[1], reverse=True)[:5]
        their_best = sorted(their_left.items(), key=lambda item: item[1], reverse=True)[:5]
        projection.append(
            {
                "game": game_number,
                "our_top": [champion for champion, _ in our_best],
                "their_top": [champion for champion, _ in their_best],
                "our_comfort_left": sum(
                    max(score, 0.0) for score in our_left.values()
                ),
                "their_comfort_left": sum(
                    max(score, 0.0) for score in their_left.values()
                ),
            }
        )
        for champion, _ in our_best + their_best:
            our_left.pop(champion, None)
            their_left.pop(champion, None)
    return projection
