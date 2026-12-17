"""The Fearless Draft engine: rules, pool bookkeeping and recommendation scoring."""

from __future__ import annotations

import pytest

from draftdesk import fearless
from draftdesk.fearless import (
    DRAFT_TEMPLATE,
    SeriesState,
    ban_impact,
    choice_distribution,
    comfort_remaining,
    expected_weight,
    legal_pool,
    rank_bans,
    rank_picks,
    series_projection,
    step,
    step_owner,
)


def test_template_has_twenty_steps():
    assert len(DRAFT_TEMPLATE) == 20


def test_template_sequence_numbers_are_contiguous():
    assert [row[0] for row in DRAFT_TEMPLATE] == list(range(1, 21))


def test_template_matches_the_competitive_order():
    sides = [side for _, side, _ in DRAFT_TEMPLATE]
    assert sides == [
        "blue", "red", "blue", "red", "blue", "red",
        "blue", "red", "red", "blue", "blue", "red",
        "red", "blue", "red", "blue",
        "red", "blue", "blue", "red",
    ]


def test_ten_bans_and_ten_picks():
    bans = [row for row in DRAFT_TEMPLATE if row[2] == "ban"]
    picks = [row for row in DRAFT_TEMPLATE if row[2] == "pick"]
    assert len(bans) == 10
    assert len(picks) == 10


def test_each_side_bans_five_and_picks_five():
    for side in ("blue", "red"):
        assert sum(1 for row in DRAFT_TEMPLATE if row[1] == side and row[2] == "ban") == 5
        assert sum(1 for row in DRAFT_TEMPLATE if row[1] == side and row[2] == "pick") == 5


def test_step_lookup():
    assert step(1) == ("blue", "ban")
    assert step(7) == ("blue", "pick")
    assert step(20) == ("red", "pick")


def test_step_rejects_out_of_range():
    with pytest.raises(IndexError):
        step(21)


def test_step_owner_from_blue_chair():
    assert step_owner(1, "blue") == "us"
    assert step_owner(1, "red") == "them"


def test_step_owner_from_red_chair():
    assert step_owner(2, "red") == "us"
    assert step_owner(7, "red") == "them"


def test_legal_pool_removes_every_blocked_source():
    pool = legal_pool(["A", "B", "C", "D"], banned=["A"], picked=["B"], burned=["C"])
    assert pool == ["D"]


def test_legal_pool_without_blocks_keeps_order():
    assert legal_pool(["X", "Y"]) == ["X", "Y"]


def test_series_state_burned_union():
    state = SeriesState()
    state.record_game(1, ["A", "B"], ["C", "D"])
    state.record_game(2, ["E", "F"], ["A", "G"])
    assert state.burned() == {"A", "B", "C", "D", "E", "F", "G"}


def test_series_state_pool_remaining():
    state = SeriesState()
    state.record_game(1, ["A"], ["B"])
    assert state.pool_remaining(["A", "B", "C"]) == ["C"]


def test_series_state_games_played():
    state = SeriesState(our_side_of_game=["blue", "red"])
    assert state.games_played == 2


def test_choice_distribution_sums_to_one():
    pool = {"A": 0.4, "B": 0.2, "C": 0.05}
    distribution = choice_distribution(pool, ["A", "B", "C", "Z"])
    assert pytest.approx(sum(distribution.values()), abs=1e-9) == 1.0


def test_choice_distribution_ignores_champions_outside_the_pool():
    distribution = choice_distribution({"A": 0.4}, ["A", "Z"])
    assert set(distribution) == {"A"}


def test_choice_distribution_prefers_comfort():
    distribution = choice_distribution({"A": 0.9, "B": 0.1}, ["A", "B"])
    assert distribution["A"] > distribution["B"]


def test_choice_distribution_empty_pool():
    assert choice_distribution({}, ["A"]) == {}


def test_choice_distribution_no_legal_champions():
    assert choice_distribution({"A": 0.1}, []) == {}


def test_expected_weight_matches_manual_sum():
    distribution = {"A": 0.5, "B": 0.5}
    assert expected_weight(distribution, lambda champion: 1.0 if champion == "A" else -1.0) == 0.0


def test_ban_impact_removes_the_champion_value():
    pool = {"A": 0.9, "B": 0.1}
    weights = {"A": 1.0, "B": 0.0}
    impact = ban_impact(pool, ["A", "B"], lambda champion: weights[champion], "A")
    assert impact["drop"] > 0
    assert impact["replacement"] == "B"


def test_ban_impact_reports_pick_probability():
    pool = {"A": 0.9, "B": 0.1}
    impact = ban_impact(pool, ["A", "B"], lambda champion: 1.0, "A")
    assert 0.0 <= impact["their_pick_probability"] <= 1.0
    assert impact["their_pick_probability"] > 0.5


def test_ban_impact_of_irrelevant_champion_is_small():
    pool = {"A": 0.9, "B": 0.1}
    weights = {"A": 1.0, "B": 0.0}
    impact = ban_impact(pool, ["A", "B"], lambda champion: weights[champion], "B")
    assert impact["drop"] <= 0.05


def test_rank_bans_orders_by_drop():
    pool = {"A": 0.6, "B": 0.3, "C": 0.1}
    weights = {"A": 1.0, "B": 0.5, "C": 0.0}
    rows = rank_bans(pool, ["A", "B", "C"], lambda champion: weights[champion], weights, top=3)
    assert rows[0]["champion"] == "A"
    assert rows[0]["drop"] >= rows[-1]["drop"]


def test_rank_bans_respects_top_limit():
    pool = {name: 1 / 5 for name in "ABCDE"}
    rows = rank_bans(pool, list("ABCDE"), lambda champion: 1.0, top=2)
    assert len(rows) == 2


def test_rank_bans_includes_model_weight_when_given():
    pool = {"A": 1.0}
    rows = rank_bans(pool, ["A"], lambda champion: 1.0, {"A": 0.42})
    assert rows[0]["model_weight"] == 0.42


def test_rank_picks_prefers_high_value_high_comfort():
    pool = {"A": 0.7, "B": 0.2}
    weights = {"A": 0.5, "B": 0.9}
    rows = rank_picks(pool, ["A", "B"], lambda champion: weights[champion], top=2)
    assert rows[0]["champion"] == "A"
    assert rows[0]["score"] > rows[1]["score"]


def test_comfort_remaining_counts_burned_top_picks():
    pool = {"A": 0.5, "B": 0.3, "C": 0.2}
    result = comfort_remaining(pool, burned=["A"], top=3)
    assert result["remaining"] == 2
    assert result["burned"] == ["A"]
    assert 0 < result["score_share"] < 1


def test_comfort_remaining_with_nothing_burned_is_full():
    pool = {"A": 0.5, "B": 0.5}
    result = comfort_remaining(pool, burned=[], top=2)
    assert result["score_share"] == 1.0


def test_comfort_remaining_empty_pool():
    result = comfort_remaining({}, burned=[], top=5)
    assert result == {"top": 5, "total": 0, "remaining": 0, "share": 0.0, "burned": []}


def test_series_projection_has_one_row_per_game():
    projection = series_projection({"A": 1.0}, {"B": 1.0}, games=5)
    assert [row["game"] for row in projection] == [1, 2, 3, 4, 5]


def test_series_projection_burns_champions_between_games():
    our = {f"A{i}": 1.0 for i in range(12)}
    their = {f"B{i}": 1.0 for i in range(12)}
    projection = series_projection(our, their, games=3)
    assert projection[0]["our_comfort_left"] > projection[-1]["our_comfort_left"]
    first = set(projection[0]["our_top"])
    later = set(projection[-1]["our_top"])
    assert not (first & later)


def test_series_projection_top_lists_have_five_names():
    our = {f"A{i}": 1.0 for i in range(12)}
    projection = series_projection(our, {}, games=2)
    assert len(projection[0]["our_top"]) == 5


def test_step_owner_with_red_side_pick():
    assert step_owner(9, "red") == "us"
    assert fearless_step(9) == ("red", "pick")


def fearless_step(sequence: int) -> tuple[str, str]:
    return fearless.step(sequence)
