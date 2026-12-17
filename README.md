# DraftDesk

**Opponent draft scouting, Fearless-ready series planning and live win probability for League of Legends coaches.** Built for *Cloud9 × JetBrains: Sky's The Limit Hackathon 2026* — Category 2 (LoL Macro Scouting & Draft Management).

Live app: **https://kim006z.github.io/draftdesk/**

---

## The problem

A LoL coach walks into match day with three questions:

1. **What does this opponent actually draft?** Not "what is meta" — what *they* pick, what opponents ban off them, what they take in the first rotation, and on which side.
2. **What will a Fearless series take away?** By game four up to 40 champions are gone. Which comfort picks die first, and who runs out of answers?
3. **What is this draft worth?** If we ban their comfort champion, what do they take instead, and how much win probability did we just buy?

DraftDesk answers all three from the official GRID event feed, in one screen, with the sample size attached to every number.

## What it does

| View | What a coach gets |
| --- | --- |
| **Scout** | Per-team threat board (comfort × conversion), bans they draw, first-rotation tells, side and patch splits, and the lineup's champion pools — every rate with its sample size |
| **Draft Room** | The full 20-step competitive draft with Fearless rules enforced, a shrinking champion pool, both sides' remaining comfort, a ranked ban board that says *what they take instead*, and a live win probability |
| **Evidence** | Forward validation (AUC, log loss, calibration), rolling-scouting hit rates, Fearless pool statistics, and the method with its limits spelled out |

## Data

Numbers come from the hackathon's official GRID drop (`cloud9esports/stl-hackathon-2026-grid-starter`): 745 League of Legends series across LCK, LEC, LCS and LTA, 2025–2026. The pipeline joins the per-series event feeds (draft actions: 10 picks + 10 bans per game) with `meta/games.csv` (sides, patch, winner) and `meta/rosters.csv` (player ↔ champion), keeping only valid sessions with a complete draft.

**Result: 1,678 games / 725 series / 44 teams / 154 champions / 28 patches / 33,560 draft actions.**

The GRID data is licensed for the hackathon only and is **never committed**. The site ships aggregates and model coefficients — rates, counts, ratings, weights — not match rows or raw events.

## Results (chronological holdout, 1,174 games train → 504 games test)

| Fit | AUC | Log loss | Accuracy |
| --- | --- | --- | --- |
| Team form only (Elo) | 0.672 | 0.668 | 62.3% |
| Draft only (champion weights) | 0.559 | 0.690 | 53.0% |
| **Form + draft** | **0.684** | **0.664** | **64.5%** |

Rolling scouting (30-game window, scored on the game that followed):

* the opponent's **top-3 comfort shortlist contains a champion they actually picked in 31.5%** of team-games (top-5: 47.0%),
* the **top-3 bans we predict opponents will spend hit 60.8%** of the time (top-5: 75.2%),

Fearless: in the 74 series that ran four or more games, an average of **43.9 champions were burned** (max 50).

The honest read: **team form carries most of the signal and champion identity alone barely beats chance forward in time**, because champion value moves with every patch. That is why the ban board ranks on opponent tendency rather than pretending champion weights are certainty, and why every recommendation reports how much of the opponent's pool it removes. The model's job is to move the number a useful amount and say how sure it is — not to look impressive on a leaderboard.

## Run it

```bash
git clone https://github.com/kim006z/draftdesk.git && cd draftdesk

# the licensed data, outside the project (never committed)
git clone --filter=blob:none --sparse https://github.com/cloud9esports/stl-hackathon-2026-grid-starter
cd stl-hackathon-2026-grid-starter && git sparse-checkout set lol meta && cd ..

python3 -m draftdesk build --data-dir ../stl-hackathon-2026-grid-starter   # ~90s, writes web/data/
python3 -m http.server 8000 --directory web                                # open http://localhost:8000
```

No dependencies beyond `numpy` (the model is plain NumPy; the front end is vanilla JS and needs no build step).

```bash
python3 -m pytest          # 113 tests: parsing, aggregation, model, Fearless rules, export
```

## How it is built

```
draftdesk/
  grid.py         streaming reader for the zstd JSONL feeds, draft-action extraction
  dataset.py      join feeds + meta into one game-level dataset (valid sessions only)
  tendencies.py   comfort / edge / threat aggregation with empirical-Bayes shrinkage
  model.py        chronological Elo + L2 logistic champion weights, forward validation
  scouting.py     rolling 30-game scouting, scored game by game
  fearless.py     draft order, legal pool, ban impact, series projection
  export.py       aggregates and coefficients → web/data/*.json
  cli.py          python -m draftdesk build | inspect
web/              static app (no framework, no bundler)
tests/            113 pytest tests
```

**Design choices worth knowing**

* *Shrinkage everywhere.* Comfort is shrunk toward the league pick rate with a prior worth six team-games; edge is shrunk toward zero with a prior worth eight picks. A 2-pick sample never outranks a 30-pick sample.
* *No leakage.* Elo is computed only from games played before the game being predicted, and the forward report fits on the earlier 70% chronologically.
* *Ban impact is an expectation, not a prophecy.* We model the opponent's pick distribution over the legal pool (a softmax over comfort), remove the banned champion, and report the change in their expected draft value plus the champion they take instead.
* *Fearless is a first-class state.* The draft room tracks burned champions per side, shows remaining comfort as a share of the full pool, and projects which comfort picks die first.

## JetBrains tooling

* **PyCharm 2025.3 (JetBrains IDE).** The package was analysed headlessly with PyCharm's inspection engine and a committed inspection profile:

  ```bash
  pycharm/bin/inspect.sh . docs/jetbrains/inspection/profile-DraftDesk.xml docs/jetbrains/inspection -v2
  ```

  It caught a dead parameter (`index` in `prior_agreement`), an unused import (`fearless` in `export.py`), a redundant return form in `dataset.py` and a redundant local in `web/app.js` — all fixed. The raw reports and the profile are in [`docs/jetbrains/`](docs/jetbrains/), together with the two warnings that turned out to be environment artefacts (no interpreter attached during the run) rather than code defects.
* **JetBrains agent guidance.** `AGENTS.md` and `.junie/guidelines.md` are written for JetBrains coding agents (Junie, or any ACP agent routed through Air): the data rule, the aggregates-only export rule, the shrinkage and no-leakage rules, and the "tests before claims" rule.

## Licence

Code: MIT (see `LICENSE`). GRID match data: proprietary, licensed for the hackathon only — not included in this repository and not redistributed by the deployed site.
