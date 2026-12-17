"""The draft value model: Elo, logistic fit metrics and the forward report."""

from __future__ import annotations

import pytest

from draftdesk import model
from conftest import make_game


def test_sigmoid_is_stable_at_extremes():
    assert model._sigmoid(__import__("numpy").array([-1000.0]))[0] == pytest.approx(0.0, abs=1e-12)
    assert model._sigmoid(__import__("numpy").array([1000.0]))[0] == pytest.approx(1.0, abs=1e-12)


def test_sigmoid_midpoint():
    assert model._sigmoid(__import__("numpy").array([0.0]))[0] == pytest.approx(0.5)


def test_elo_history_contains_each_game(games):
    history = model.compute_elo(games)
    assert set(history) == {game.game_id for game in games}


def test_elo_starts_at_the_initial_rating(games):
    history = model.compute_elo(games)
    first = history["game-0"]
    assert first["blue"] == model.ELO_START
    assert first["red"] == model.ELO_START


def test_elo_moves_after_a_result(games):
    history = model.compute_elo(games)
    assert history["game-1"]["blue"] > model.ELO_START


def test_final_elo_is_sorted_by_strength(games):
    final = model.final_elo(games)
    assert final["blue-team"] > final["red-team"]


def test_vocabulary_is_sorted_and_unique(games):
    vocabulary = model.champion_vocabulary(games)
    assert vocabulary == sorted(set(vocabulary))


def test_design_matrix_shape(games):
    vocabulary = model.champion_vocabulary(games)
    X, y = model._design(games, vocabulary, True, True, model.compute_elo(games))
    assert X.shape == (3, len(vocabulary) + 2)
    assert y.shape == (3,)


def test_design_row_marks_picks_with_sign():
    vocabulary = model.champion_vocabulary([make_game()])
    game = make_game()
    X, _ = model._design([game], vocabulary, True, False, model.compute_elo([game]))
    index = vocabulary.index("Aatrox")
    assert X[0, index] == 1.0
    red_index = vocabulary.index("Anivia")
    assert X[0, red_index] == -1.0


def test_fit_returns_model_with_weights(games):
    fitted = model.fit(games)
    assert len(fitted.weights) == len(fitted.vocabulary)
    assert abs(fitted.intercept) < 50


def test_predict_is_a_probability(games):
    fitted = model.fit(games)
    probability = fitted.predict(["Aatrox"], ["Anivia"])
    assert 0.0 <= probability <= 1.0


def test_predict_uses_team_form():
    """A form term fitted on a team that keeps winning must reward higher Elo."""

    winning = [make_game(index, blue_won=True, series_id=f"s{index}") for index in range(12)]
    fitted = model.fit(winning)
    strong = fitted.predict(["Aatrox"], ["Anivia"], blue_elo=1700, red_elo=1400)
    weak = fitted.predict(["Aatrox"], ["Anivia"], blue_elo=1400, red_elo=1700)
    assert fitted.form_slope > 0
    assert strong > weak


def test_champion_weight_unknown_is_zero(games):
    fitted = model.fit(games)
    assert fitted.champion_weight("NotAChampion") == 0.0


def test_draft_score_is_antisymmetric(games):
    fitted = model.fit(games)
    assert fitted.draft_score(["A"], ["B"]) == pytest.approx(-fitted.draft_score(["B"], ["A"]))


def test_form_only_model_has_no_draft_effect(games):
    fitted = model.fit(games, use_draft=False)
    assert fitted.draft_score(["Aatrox"], ["Anivia"]) == 0.0


def test_model_to_dict_lists_every_champion(games):
    fitted = model.fit(games)
    payload = fitted.to_dict()
    assert len(payload["champions"]) == len(fitted.vocabulary)
    assert "intercept" in payload
    assert "form_slope" in payload


def test_roc_auc_perfect_separation():
    assert model.roc_auc([0.1, 0.2, 0.8, 0.9], [0, 0, 1, 1]) == pytest.approx(1.0)


def test_roc_auc_inverted_separation():
    assert model.roc_auc([0.9, 0.8, 0.2, 0.1], [0, 0, 1, 1]) == pytest.approx(0.0)


def test_roc_auc_single_class_is_half():
    assert model.roc_auc([0.3, 0.6], [1, 1]) == 0.5


def test_roc_auc_handles_ties():
    assert model.roc_auc([0.5, 0.5, 0.5, 0.5], [0, 1, 0, 1]) == pytest.approx(0.5)


def test_log_loss_of_confident_correct_predictions_is_small():
    assert model.log_loss([0.99, 0.99], [1, 1]) < 0.02


def test_log_loss_of_confident_wrong_predictions_is_large():
    assert model.log_loss([0.01, 0.01], [1, 1]) > 4


def test_brier_score_range():
    assert 0 <= model.brier([0.5, 0.5], [0, 1]) < 0.5


def test_evaluate_returns_expected_keys(games):
    fitted = model.fit(games)
    metrics = model.evaluate(fitted, games)
    assert {"n", "auc", "log_loss", "brier", "accuracy", "baseline_accuracy"} <= set(metrics)
    assert metrics["n"] == 3


def test_calibration_table_buckets_add_up(games):
    fitted = model.fit(games)
    scores = [model.predict_from_game(fitted, game) for game in games]
    table = model.calibration_table(scores, [1, 0, 1], bins=5)
    assert sum(row["n"] for row in table) == 3


def test_forward_report_structure(games):
    report = model.forward_report(games, split=0.66)
    assert report["split"]["train_n"] == 1
    assert report["split"]["test_n"] == 2
    assert set(report["combined"]) >= {"auc", "log_loss", "accuracy"}


def test_predict_from_game_uses_the_game_picks(games):
    fitted = model.fit(games)
    value = model.predict_from_game(fitted, games[0])
    assert 0 <= value <= 1
