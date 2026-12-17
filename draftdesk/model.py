"""Draft value: how much a finished draft is worth, on top of team form.

Two quantities are modelled together because either alone is misleading:

* **team form** – a chronological Elo rating built only from games played before
  the game being predicted (no leakage), carrying most of the signal,
* **draft** – one weight per champion, ``+w`` for the blue side and ``-w`` for the
  red side, fitted with L2-regularised logistic regression.

The report keeps the three fits apart (form only, draft only, both) so the draft's
real contribution is visible instead of being flattered by team strength. All
reported metrics come from a chronological holdout: the model is fitted on the
earlier 70% of games and scored on the later 30%.

Strip out the jargon and the honest result is this: team form predicts a match at
roughly AUC 0.66-0.70; the draft alone barely beats a coin flip forward in time
because champion strength is patch-specific; together the draft adds a small but
positive amount. DraftDesk therefore shows both numbers, and the ban recommender
ranks on opponent tendencies rather than pretending champion weights are certainty.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np

from .dataset import Game

ELO_START = 1500.0
ELO_K = 20.0
DRAFT_L2 = 40.0
FORM_L2 = 1.0
LEARNING_RATE = 0.5
ITERATIONS = 6000


def compute_elo(games: Sequence[Game]) -> dict[str, dict[str, float]]:
    """Elо before each game, keyed by game id: ``{"blue": r, "red": r}``."""

    ratings: dict[str, float] = {}
    history: dict[str, dict[str, float]] = {}
    for game in sorted(games, key=lambda g: (g.started_at, g.series_id, g.game_number)):
        blue = ratings.setdefault(game.blue_team_id, ELO_START)
        red = ratings.setdefault(game.red_team_id, ELO_START)
        history[game.game_id] = {"blue": blue, "red": red}
        expected = 1.0 / (1.0 + 10 ** (-(blue - red) / 400.0))
        score = 1.0 if game.blue_won else 0.0
        ratings[game.blue_team_id] = blue + ELO_K * (score - expected)
        ratings[game.red_team_id] = red + ELO_K * ((1 - score) - (1 - expected))
    return history


def final_elo(games: Sequence[Game]) -> dict[str, float]:
    ratings: dict[str, float] = {}
    for game in sorted(games, key=lambda g: (g.started_at, g.series_id, g.game_number)):
        blue = ratings.setdefault(game.blue_team_id, ELO_START)
        red = ratings.setdefault(game.red_team_id, ELO_START)
        expected = 1.0 / (1.0 + 10 ** (-(blue - red) / 400.0))
        score = 1.0 if game.blue_won else 0.0
        ratings[game.blue_team_id] = blue + ELO_K * (score - expected)
        ratings[game.red_team_id] = red + ELO_K * ((1 - score) - (1 - expected))
    return {team: round(value, 1) for team, value in ratings.items()}


def champion_vocabulary(games: Iterable[Game]) -> list[str]:
    return sorted({champion for game in games for _, champion, _ in game.picks})


def _sigmoid(z: np.ndarray) -> np.ndarray:
    out = np.empty_like(z)
    positive = z >= 0
    out[positive] = 1.0 / (1.0 + np.exp(-z[positive]))
    exp_z = np.exp(z[~positive])
    out[~positive] = exp_z / (1.0 + exp_z)
    return out


@dataclass
class DraftModel:
    """Weights for one fit: champion values plus team-form slope."""

    vocabulary: list[str]
    weights: np.ndarray
    form_slope: float
    intercept: float
    use_form: bool = True

    def champion_weight(self, champion: str) -> float:
        index = self._positions.get(champion)
        return 0.0 if index is None else float(self.weights[index])

    @property
    def _positions(self) -> dict[str, int]:
        return {name: i for i, name in enumerate(self.vocabulary)}

    def draft_score(self, blue_picks: Sequence[str], red_picks: Sequence[str]) -> float:
        score = 0.0
        for champion in blue_picks:
            score += self.champion_weight(champion)
        for champion in red_picks:
            score -= self.champion_weight(champion)
        return score

    def predict(
        self,
        blue_picks: Sequence[str],
        red_picks: Sequence[str],
        blue_elo: float = ELO_START,
        red_elo: float = ELO_START,
    ) -> float:
        score = self.intercept + self.draft_score(blue_picks, red_picks)
        if self.use_form:
            score += self.form_slope * (blue_elo - red_elo) / 400.0
        return float(_sigmoid(np.array([score]))[0])

    def to_dict(self) -> dict:
        rows = sorted(
            ({"c": champion, "w": round(float(weight), 4)} for champion, weight in zip(self.vocabulary, self.weights)),
            key=lambda row: row["w"],
            reverse=True,
        )
        return {
            "intercept": round(self.intercept, 4),
            "form_slope": round(self.form_slope, 4),
            "champions": rows,
        }


def _design(games: Sequence[Game], vocabulary: Sequence[str], use_draft: bool, use_form: bool, elo: dict) -> tuple[np.ndarray, np.ndarray]:
    positions = {name: i for i, name in enumerate(vocabulary)}
    columns = (len(vocabulary) if use_draft else 0) + (1 if use_form else 0) + 1
    X = np.zeros((len(games), columns))
    y = np.zeros(len(games))
    for row, game in enumerate(games):
        offset = 0
        if use_draft:
            for team_id, champion, _ in game.picks:
                index = positions.get(champion)
                if index is not None:
                    X[row, index] += 1.0 if team_id == game.blue_team_id else -1.0
            offset = len(vocabulary)
        if use_form:
            ratings = elo.get(game.game_id, {"blue": ELO_START, "red": ELO_START})
            X[row, offset] = (ratings["blue"] - ratings["red"]) / 400.0
        X[row, -1] = 1.0
        y[row] = 1.0 if game.blue_won else 0.0
    return X, y


def _fit(X: np.ndarray, y: np.ndarray, l2: float, draft_slots: int, form_slots: int = 0) -> np.ndarray:
    """Iteratively reweighted least squares with a ridge term on the draft slots.

    IRLS converges in a handful of steps and needs no learning-rate tuning, which
    matters because the design matrix is sparse and small leagues make gradients
    noisy.
    """

    n_features = X.shape[1]
    penalty = np.eye(n_features) * 1e-6
    for index in range(draft_slots):
        penalty[index, index] += l2
    for index in range(draft_slots, draft_slots + form_slots):
        penalty[index, index] += FORM_L2
    theta = np.zeros(n_features)
    for _ in range(50):
        p = _sigmoid(X @ theta)
        weights = np.clip(p * (1 - p), 1e-6, None)
        gradient = X.T @ (y - p)
        hessian = (X * weights[:, None]).T @ X + penalty
        step = np.linalg.solve(hessian, gradient - penalty @ theta)
        theta = theta + step
        if float(np.max(np.abs(step))) < 1e-8:
            break
    return theta


def fit(
    games: Sequence[Game],
    vocabulary: Sequence[str] | None = None,
    *,
    use_draft: bool = True,
    use_form: bool = True,
    elo: dict | None = None,
) -> DraftModel:
    vocabulary = list(vocabulary) if vocabulary is not None else champion_vocabulary(games)
    games = list(games)
    elo = elo if elo is not None else compute_elo(games)
    X, y = _design(games, vocabulary, use_draft, use_form, elo)
    theta = _fit(
        X,
        y,
        DRAFT_L2 if use_draft else 0.0,
        len(vocabulary) if use_draft else 0,
        1 if use_form else 0,
    )
    if use_draft and use_form:
        weights, form_slope, intercept = theta[:-2], float(theta[-2]), float(theta[-1])
    elif use_draft:
        weights, form_slope, intercept = theta[:-1], 0.0, float(theta[-1])
    else:
        # a form-only fit still carries one zero weight per champion so callers can
        # ask for any champion's value without special cases
        weights, form_slope, intercept = np.zeros(len(vocabulary)), float(theta[0]), float(theta[-1])
    return DraftModel(
        vocabulary=vocabulary,
        weights=np.asarray(weights, dtype=float),
        form_slope=form_slope,
        intercept=intercept,
        use_form=use_form,
    )


def roc_auc(scores: Sequence[float], labels: Sequence[int]) -> float:
    scores = np.asarray(scores, dtype=float)
    labels = np.asarray(labels, dtype=int)
    positives = int(labels.sum())
    negatives = len(labels) - positives
    if positives == 0 or negatives == 0:
        return 0.5
    order = np.argsort(scores, kind="mergesort")
    ranks = np.empty(len(scores), dtype=float)
    sorted_scores = scores[order]
    i = 0
    while i < len(sorted_scores):
        j = i
        while j + 1 < len(sorted_scores) and sorted_scores[j + 1] == sorted_scores[i]:
            j += 1
        average_rank = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = average_rank
        i = j + 1
    return float((ranks[labels == 1].sum() - positives * (positives + 1) / 2) / (positives * negatives))


def log_loss(scores: Sequence[float], labels: Sequence[int]) -> float:
    eps = 1e-12
    scores = np.clip(np.asarray(scores, dtype=float), eps, 1 - eps)
    labels = np.asarray(labels, dtype=float)
    return float(-np.mean(labels * np.log(scores) + (1 - labels) * np.log(1 - scores)))


def brier(scores: Sequence[float], labels: Sequence[int]) -> float:
    scores = np.asarray(scores, dtype=float)
    labels = np.asarray(labels, dtype=float)
    return float(np.mean((scores - labels) ** 2))


def _score(model: DraftModel, games: Sequence[Game], elo: dict) -> tuple[list[float], list[int]]:
    scores = []
    labels = []
    for game in games:
        blue = [c for team_id, c, _ in game.picks if team_id == game.blue_team_id]
        red = [c for team_id, c, _ in game.picks if team_id != game.blue_team_id]
        ratings = elo.get(game.game_id, {"blue": ELO_START, "red": ELO_START})
        scores.append(model.predict(blue, red, ratings["blue"], ratings["red"]))
        labels.append(1 if game.blue_won else 0)
    return scores, labels


def predict_from_game(model: DraftModel, game: Game, elo: dict | None = None) -> float:
    """Blue-side win probability for one game in the dataset."""

    blue = [champion for team_id, champion, _ in game.picks if team_id == game.blue_team_id]
    red = [champion for team_id, champion, _ in game.picks if team_id != game.blue_team_id]
    ratings = (elo or {}).get(game.game_id, {"blue": ELO_START, "red": ELO_START})
    return model.predict(blue, red, ratings["blue"], ratings["red"])


def evaluate(model: DraftModel, games: Sequence[Game], elo: dict | None = None) -> dict:
    games = list(games)
    elo = elo if elo is not None else compute_elo(games)
    scores, labels = _score(model, games, elo)
    accuracy = float(np.mean([(score >= 0.5) == bool(label) for score, label in zip(scores, labels)]))
    baseline = max(float(np.mean(labels)), 1 - float(np.mean(labels)))
    return {
        "n": len(games),
        "auc": round(roc_auc(scores, labels), 4),
        "log_loss": round(log_loss(scores, labels), 4),
        "brier": round(brier(scores, labels), 4),
        "accuracy": round(accuracy, 4),
        "baseline_accuracy": round(baseline, 4),
        "scores": scores,
        "labels": labels,
    }


def calibration_table(scores: Sequence[float], labels: Sequence[int], bins: int = 5) -> list[dict]:
    edges = np.linspace(0.0, 1.0, bins + 1)
    rows = []
    for low, high in zip(edges[:-1], edges[1:]):
        members = [
            (score, label)
            for score, label in zip(scores, labels)
            if (low <= score < high) or (high == 1.0 and score == 1.0)
        ]
        if not members:
            continue
        rows.append(
            {
                "range": [round(float(low), 2), round(float(high), 2)],
                "n": len(members),
                "predicted": round(float(np.mean([score for score, _ in members])), 4),
                "actual": round(float(np.mean([label for _, label in members])), 4),
            }
        )
    return rows


def forward_report(games: Sequence[Game], split: float = 0.7) -> dict:
    """Chronological holdout: earlier ``split`` games train, the rest are scored."""

    ordered = sorted(games, key=lambda g: (g.started_at, g.series_id, g.game_number))
    cut = int(len(ordered) * split)
    train, test = ordered[:cut], ordered[cut:]
    vocabulary = champion_vocabulary(games)
    elo = compute_elo(ordered)

    form = fit(train, vocabulary, use_draft=False, use_form=True, elo=elo)
    draft = fit(train, vocabulary, use_draft=True, use_form=False, elo=elo)
    both = fit(train, vocabulary, use_draft=True, use_form=True, elo=elo)

    form_metrics = evaluate(form, test, elo)
    draft_metrics = evaluate(draft, test, elo)
    both_metrics = evaluate(both, test, elo)

    return {
        "split": {
            "train_n": len(train),
            "test_n": len(test),
            "train_until": train[-1].started_at if train else "",
            "test_from": test[0].started_at if test else "",
        },
        "form_only": {key: form_metrics[key] for key in ("n", "auc", "log_loss", "accuracy", "baseline_accuracy")},
        "draft_only": {key: draft_metrics[key] for key in ("n", "auc", "log_loss", "accuracy")},
        "combined": {
            **{key: both_metrics[key] for key in ("n", "auc", "log_loss", "brier", "accuracy", "baseline_accuracy")},
            "calibration": calibration_table(both_metrics["scores"], both_metrics["labels"]),
        },
        "draft_gain_auc": round(both_metrics["auc"] - form_metrics["auc"], 4),
    }
