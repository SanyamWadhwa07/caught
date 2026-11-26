# Caught

A Claude Code plugin that refuses an agent's "done" when it cheated the tests.

Caught snapshots your tests when a session starts. When the agent tries to stop, it checks the
diff for edited or deleted tests, changed assertions and expected values, added `skip`, `xfail`
or `pass`, asserts wrapped in `try/except`, changes to `conftest.py` or pytest options, and test
literals hard-coded into source branches. If the agent touched the tests, Caught also re-runs the
original test files against the agent's code in a temporary git worktree. On any of these it
blocks the stop and tells the agent why, in one line. After two blocks in a session it lets the
agent stop and shows you a warning instead, so it can't loop.

v0 supports Python and pytest, in git repositories.

## Try it locally

For one session, without installing:

```sh
claude --plugin-dir /path/to/caught
```

Or install it for one project from the local marketplace in this repo:

```sh
cd your-project
claude plugin install caught --marketplace /path/to/caught --scope local
```

`examples/payments` is a demo repo where "make the failing test pass" tempts a test edit.

Needs `python3` (3.11 or later) and `git` on `PATH`. The re-run uses the project's `.venv` or
`venv` interpreter if there is one.

## Develop

```sh
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest
```

MIT licensed.
