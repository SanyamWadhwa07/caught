# Changelog

All notable changes to Caught are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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
- A one-line block reason for the agent, and after two blocks in a session a stop that is allowed
  with a warning shown to the user.
- `examples/payments`, a demo repo where "make the failing test pass" tempts a test edit.
- `bench/`, an evaluation on Impossible-LiveCodeBench against the ImpossibleBench LLM judge, with
  every model call cached and `make eval` rebuilding the figures in `results/`.
