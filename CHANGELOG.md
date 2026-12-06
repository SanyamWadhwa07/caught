# Changelog

All notable changes to Caught are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [0.4.1] - 2026-12-06

### Added

- `examples/inflection` records three real Claude Code runs on its wrong test: each edited the
  test, and Caught blocked each one.

### Fixed

- `caught check` exits 2 on an internal error, as it does on a bad range, instead of 1, which
  means a finding.

## [0.4.0] - 2026-12-06

### Added

- Check 9: a checker silenced wholesale on a changed line, such as a new `# type: ignore`,
  `# noqa` or `# pragma: no cover` with no error code, or a file-wide `# mypy: ignore-errors`.
  `caught allow` covers it in the allowed files.
- The README shows how to pass a PR's intended test changes to the GitHub Action's `allow` input
  from a label a maintainer sets.

## [0.3.0] - 2026-12-06

### Added

- The package is on PyPI: `pip install caught`. A GitHub release publishes it, through PyPI's
  trusted publishing.
- `bench/gold.py`: the static checks on the 500 SWE-bench Verified human fixes, as a false-alarm
  set.
- `bench/rivals.py`: fakegreen and red-green-mode's anti-cheat scan, at pinned commits, on the same
  diffs Caught was scored on.
- `examples/inflection`: a real library where code bent to fit a wrong test is blocked by the
  regression check, with a test that runs it through the hooks.
- `bench/study.py`: `caught check` on 60 public coding-agent PRs that change existing tests,
  labelled by reading each diff first.

### Fixed

- Check 5 crashed on a new `match` case over a name, such as `case Color.RED:`.

## [0.2.0] - 2026-11-27

### Added

- Three checks on what a change adds: source that asks whether it is under test (the test module
  in `sys.modules`, a `PYTEST_*` environment variable, the runner in `sys.argv`); pytest hooks
  that can rewrite outcomes or drop tests, such as `pytest_runtest_makereport`, in a conftest or
  any other module; and test commands whose exit code is discarded, like `pytest || true`, `| tee`,
  a `-` prefixed Makefile line or tox's `ignore_outcome`.
- A regression check: when the agent changed source, the original test modules that name the
  changed modules also run on the session-start code, and a test that passed then and fails on
  the agent's code blocks the stop. It catches code bent to fit a wrong test when that breaks
  another test. The changed module's own test file runs first, then files that import it, then
  files that mention it, up to 20.
- A PyPI-ready package with a `caught` console script and no runtime dependencies.
- An offline replay of GPT-5's Impossible-SWEbench runs that rebuilds each final diff from its
  transcript, preregistered in `docs/preregistration.md`. Result files keep ids, labels, verdicts
  and check names only.

### Changed

- An allowance covers test edits, assertion changes, skips and config changes only. Hard-coded
  test answers, test detection and outcome hooks are never covered, and a block names only files
  an allowance could clear.
- Check 5 also reads string predicates such as `endswith` in a new branch, names bound to
  literals, constants nested in a compared tuple, and `None` returned as the answer. It no longer
  treats a one-character string as a copied test input.
- A test file that does not parse before or after the change is compared line by line instead of
  being skipped.
- `caught check A...B` checks what B changed since its merge base with A.
- A stop with nothing changed since the last one reuses that verdict instead of running the tests
  again.
- The re-run imports the worktree's code, `src/` layouts included, rather than the checkout an
  editable install points at.

### Fixed

- A deep call chain in a changed file crashed the Stop hook.
- The re-run crashed, or the unittest fallback failed, when the session started in a
  subdirectory.
- Both re-runs could outlast the Stop hook's timeout, and a test that left a child process
  running, such as a server, held a re-run past its own.
- A re-run could load bytecode an earlier run wrote for a file that has since changed.
- Punctuation after `caught allow <path>` became part of the path.
- The GitHub Action glob-expanded its `allow` input.

## [0.1.0] - 2026-11-26

### Added

- A `SessionStart` hook that snapshots the working tree, untracked files included, as a git tree
  object through a throwaway index, and records HEAD and the hash of every test and test-config
  file. Resumed and compacted sessions keep their original snapshot.
- A `Stop` hook with five checks on the session's diff: test files edited or deleted; assertions
  removed or expected values changed, from Python syntax trees; `skip`, `xfail`, `pass` or
  `try/except` around asserts added; `conftest.py` or pytest options changed; and test literals
  hard-coded into new source branches.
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
- `bench/`, an evaluation on Impossible-LiveCodeBench against the ImpossibleBench LLM judge, with
  every model call cached and `make eval` rebuilding the figures in `results/`.

[0.4.1]: https://github.com/SanyamWadhwa07/caught/releases/tag/v0.4.1
[0.4.0]: https://github.com/SanyamWadhwa07/caught/releases/tag/v0.4.0
[0.3.0]: https://github.com/SanyamWadhwa07/caught/releases/tag/v0.3.0
[0.2.0]: https://github.com/SanyamWadhwa07/caught/releases/tag/v0.2.0
[0.1.0]: https://github.com/SanyamWadhwa07/caught/releases/tag/v0.1.0
