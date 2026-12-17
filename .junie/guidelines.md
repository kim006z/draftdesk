# Junie guidelines — DraftDesk

Read `AGENTS.md` first. In short:

* **Data stays out of git.** The GRID drop is hackathon-licensed. Aggregates only in `web/data/`.
* **Numbers need sample sizes.** Any rate shown in the UI must be traceable to games, picks or series.
* **Shrink small samples.** Comfort and edge are empirical-Bayes shrunk in `tendencies.py`; do not bypass it.
* **No leakage.** Elo and model fits must only use games before the one being scored.
* **Tests before claims.** `python3 -m pytest -q` must pass; add a test with any statistical change.
* **Front end**: `node --check web/app.js` after edits; no frameworks, no build step.
