# Working on DraftDesk

Rules for any coding agent (Junie, Claude Code, Codex) touching this repository.

## Never commit the data

The GRID hackathon drop is licensed for the hackathon only. Never add it, or any
extract of it, to this repository: no `*.zst`, `*.jsonl`, `meta/*.csv` copies,
databases or parquet caches. Derived data goes to `build/` (git-ignored) and only
aggregates and model coefficients may be written to `web/data/`.

Before committing: `git diff --cached --name-only` and check nothing under
`build/` or matching those patterns is staged.

## The pipeline

1. `draftdesk/grid.py` reads one zstd JSONL feed per series and pulls draft actions.
2. `draftdesk/dataset.py` joins feeds with `meta/` into game rows (valid sessions, complete drafts only).
3. `draftdesk/tendencies.py`, `model.py`, `scouting.py`, `fearless.py` compute the analytics.
4. `draftdesk/export.py` writes `web/data/`; the browser does the rest.

## House style

* Python 3.12+, typed function signatures, dataclasses for records.
* Every public function has a docstring that says *why* it exists, not what the signature says.
* No new dependencies: NumPy is the only runtime dependency, and the front end is vanilla JS.
* Tests first for anything statistical: `python3 -m pytest -q` must stay green.
* Anything that reaches a coach's screen must carry its sample size.
