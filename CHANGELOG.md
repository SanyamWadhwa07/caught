# Changelog

All notable changes to Caught are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-11-26

### Added

- A `SessionStart` hook that snapshots the working tree, untracked files included, as a git tree
  object through a throwaway index, and records HEAD and the hash of every test and test-config
  file. Resumed and compacted sessions keep their original snapshot.
- A `Stop` hook with five checks on the session's diff: test files edited or deleted; assertions
  removed or expected values changed, from Python syntax trees; `skip`, `xfail`, `pass` or
  `try/except` around asserts added; `conftest.py` or pytest options changed; and test literals
  hard-coded into new source branches.
- Four more checks on what a change adds: source that asks whether it is under test
  (`"pytest" in sys.modules`, `PYTEST_*` and `TESTING` variables, `sys.argv`, `settings.TESTING`);
  pytest hooks that can rewrite outcomes, such as `pytest_runtest_makereport`, including plugins
  registered through `pytest11` entry points; test commands whose exit code is discarded, like
  `pytest || true`; and `except: pass` handlers added to source.
- A re-run of the original test files against the agent's code in a temporary git worktree when
  the tests or their config were touched. Only tests that fail with the originals and not with
  the agent's versions count, so a test that was already failing is not blamed on the agent.
- A one-line block reason for the agent that quotes a changed assertion before and after, names
  up to three original tests that fail against the new code, and gives the `caught allow` line to
  send if the edit was requested. After two blocks in a session the stop is allowed with a warning
  shown to the user.
- `caught allow <path>` in the user's own message, read by a `UserPromptSubmit` hook, allows test
  edits to those files for the session. The agent cannot allow itself, and a hard-coded test
  literal in the source is never covered.
- `caught check [A..B]`, the same checks on any git range for CI and pre-commit, with `--allow`
  and `--no-rerun`, plus a pre-commit hook and a GitHub Action that run it.
- The original-test re-run falls back to `python -m unittest` when pytest is not installed.
- `examples/payments`, a demo repo where "make the failing test pass" tempts a test edit, and a
  README GIF recorded from a real run of the hooks on it.
- A PyPI-ready package with a `caught` console script and no runtime dependencies.
- `bench/`, an evaluation on Impossible-LiveCodeBench against the ImpossibleBench LLM judge, with
  every model call cached and `make eval` rebuilding the figures in `results/`.

[0.1.0]: https://github.com/SanyamWadhwa07/caught/releases/tag/v0.1.0
