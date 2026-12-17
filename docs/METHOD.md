# Method

## Pipeline

```
GRID feeds (lol/events_{series}_grid.jsonl.zst)   meta/{games,rosters}.csv   lol/series.csv
        │                                                  │
        └──────── draftdesk/grid.py ───────────────────────┘
                     draft actions, series validity, sides
                                   │
                        draftdesk/dataset.py
             one row per game: teams, sides, patch, winner, 10 picks, 10 bans
                                   │
        ┌──────────────────────────┼───────────────────────────┐
  tendencies.py               model.py, scouting.py        export.py
  comfort / edge / threat     Elo + champion weights       aggregates → web/data
```

Only sessions GRID marks valid are kept, and only games with a complete draft (10 picks and 10 bans). In the 745-series drop that leaves 1,678 games from 725 series.

## Scouting numbers

* **comfort(c, T)** = (picks + 6 × league_pick_rate(c)) / (games(T) + 6) — shrunk so a 2-pick sample cannot outrank a 30-pick one.
* **edge(c, T)** = (wins − picks × win_rate(T)) / (picks + 8) — the team's conversion above its own baseline, shrunk toward zero.
* **threat(c, T)** = comfort × (1 + 2 × edge) — how often they get it, weighted by what they do with it.
* **presence(c, T)** = (picks + bans against) / games — how much the champion matters in their drafts at all.

Every row in the UI carries picks, bans and a Wilson interval on the win rate.

## Draft value model

* **Team form**: Elo with K = 20, computed in chronological order, and the rating *before* each game is what the model sees (no leakage).
* **Draft**: one weight per champion, +w for the blue side and −w for the red side, fitted by IRLS with an L2 penalty of 40 on champion weights and 1 on the form slope.
* **Probability**: `sigmoid(intercept + Σ picks ± w + slope × Δelo / 400)`.
* **Validation**: fit on the earlier 70% of games by date, score the later 30%. Form-only, draft-only and combined fits are reported separately so the draft's marginal contribution is visible (`+0.011` AUC).
* **Calibration**: held-out games bucketed by predicted probability, actual win rate plotted against predicted.

## Ban impact

For a candidate ban b against opponent T:

1. build their pick distribution over the legal pool: `p(c) ∝ comfort(c, T)^(1/0.35)`, with a floor so they can surprise-pick;
2. compute their expected draft value `E[w] = Σ p(c) · w(c)`;
3. remove b, recompute, and report the drop, plus the champion they take instead;
4. convert to win-probability points with `p(1−p) × Δ` at the current draft state.

This answers "what do they lose", not "what will happen". A ban that removes 12% of their expected value is a real cost to them; it is not a guarantee of anything.

## Limits, stated plainly

* No player-skill term: a substitution inside a series is invisible.
* Champion weights are fitted across all patches. The scout view's patch filter is the honest way to read one patch.
* 1,678 games is enough for team-level tendencies and thin for champion×team interaction; that is exactly why shrinkage is applied everywhere.
* Coverage is LCK, LEC, LCS and LTA 2025–2026 only. No LPL, no academy leagues.
