# Contributing to YAADO

## Branch naming and PRs

You have three options when it comes to branch pre-fix

| Branch Prefix | Description |
|---|---|
| `feature/*` | Adding a new feature or capability. |
| `fix/*` | Focused bug fixes. |
| `docs/*` | Documentation-only work. |

For example, your branch could be named `feature/some-cool-feature` if you are adding "some cool feature"

## Commit messages

You have four options when it comes to commit prefixes

| Commit Prefix | Description |
|---|---|
| `feat:` | Adding a new feature or capability. |
| `fix:` | Fixing a bug or resolving an issue. |
| `docs:` | Documentation-only changes. |
| `chore:` | Maintenance, refactoring, or updating dependencies. |

The prefix should be followed by a topic in brackets. And this is followed by a more detailed description.

For example, your commit message could be `feat(ramjet-cycle-analysis): make graphing automatic` if you are adding that feature.

## Pull requests

These rules hold for every PR. Reviews kept asking for the same things; this list is them.

1. **Definition of done for a module:** typed results, an entry in the Flight Deck GUI, usable from the bare CLI (`yaado -b`), a README, and tests. This holds even when the issue says integration is out of scope: issues for newcomers are simplified on purpose. If you deliberately leave something out, say so in the PR.
2. **Issue keywords:** write `Closes #N` when the PR fully addresses the issue, and `Refs #N` only for partial work.
3. **Drafts:** open a PR as ready for review when it is ready. Use a draft only for real work in progress.
4. **One topic per PR, independent PRs in a batch.** Dependent changes go one after another, or into one PR, and the description states the order.
5. **Tests:** run the tests of the code you changed with `uv run pytest <path>`. CI runs the full suite on every PR, so you do not have to. A PR is ready to merge only when its CI is green.
   * **Checklist honesty:** tick "I ran the tests of the code I changed" only if they passed on your last commit. Otherwise leave it unticked and say what ran.
6. **Include pictures** in the PR if relevant.
7. **Re-request the review after changes:** when a reviewer requested changes and you have made them, re-request their review. Click the circular arrows next to their name under **Reviewers**, or run `gh pr edit <number> --add-reviewer <login>`. Pushing new commits does not tell the reviewer that the PR is ready to be looked at again.

## Coding Standards & Documentation

To keep the codebase clean and maintainable, please adhere to the following documentation practices:

1. **Function Docstrings:** All functions, methods, and classes must contain clear docstrings (we use the Google-style format). Please describe what the function does, what arguments it takes, and what it returns.
2. **Folder READMEs:** Whenever a directory contains a distinct module, subsystem, or architectural concept (i.e., whenever there is something to be described at the system level), it should contain its own `README.md`. This helps new contributors understand the high-level purpose of the folder without having to read the raw code.
3. **Architecture Mirroring:** The `tests/` directory must perfectly mirror the directory structure of the main codebase. If you create a new module at `YAADO_Core/modules/powerplant/valves.py`, its tests must live at `tests/YAADO_Core/modules/powerplant/test_valves.py`.