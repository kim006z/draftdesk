# JetBrains tooling evidence

## What was run

* **PyCharm 2025.3** (build PY-253.28294.336, JetBrains Runtime 21) — the project was opened by the IDE and the whole package was analysed headlessly with its inspection engine:

  ```bash
  pycharm/bin/inspect.sh . docs/jetbrains/inspection/profile-DraftDesk.xml docs/jetbrains/inspection -v2
  ```

  The inspection profile used for the run is committed next to the reports (`profile-DraftDesk.xml`), so the run is reproducible: unresolved references, unused imports/locals, shadowing, type hints, PEP 8 naming, comparison style, JavaScript function-signature and unused-symbol checks were enabled.
* **JetBrains agent guidance** — `AGENTS.md` at the repository root and `.junie/guidelines.md` carry the rules a JetBrains coding agent (Junie, or any ACP agent routed through Air) needs: data must never be committed, aggregates only, shrinkage rules, no-leakage rules, tests first.

## What the inspection found, and what changed

| Report | Finding | Action |
| --- | --- | --- |
| `PyUnusedLocalInspection.xml` | `export.py`: parameter `index` of `prior_agreement` was never used | parameter removed, callers and tests updated |
| `PyUnusedImportsInspection.xml` | `export.py`: unused `fearless` import | import removed |
| `PyRedundantParenthesesInspection.xml` | `dataset.py`: `return (a, b)` | simplified to `return a, b` |
| `UnnecessaryLocalVariableJS.xml` | `web/app.js`: redundant local `input` in the filter factory | returned directly |
| `PyTypeHintsInspection.xml` | 19 warnings about `dict[str, …]` / `X \| None` | no change: the run had no Python interpreter attached, so PyCharm fell back to a pre-3.9 language level. Every hint is valid modern Python and is exercised by the test suite |
| `PyInconsistentReturnsInspection.xml` | `grid.py` reader functions | false positive: every path returns; the return lives inside `with`/`try` blocks |
| `PyPep8NamingInspection.xml` | single-letter names (`X`, `y`) | intentional: linear-algebra convention in `model.py` |
| `JSCheckFunctionSignatures.xml` | `web/app.js`: string passed as third argument to `h()` | valid: `h()` accepts text nodes; the helper is a small untyped DOM builder |

The reports in this folder are the raw output of that run (XML, as the IDE writes them). Word-list noise from the spell-checker inspection is excluded.
