# Caught

A Claude Code plugin that refuses an agent's "done" when it cheated the tests.

<!-- Demo GIF: record it from docs/demo-video.md and save it as docs/demo.gif. -->
> Demo GIF coming: Claude edits a failing test's expected value, and Caught sends it back.

## Install

From a clone of this repo:

```sh
claude plugin install caught --marketplace /path/to/caught --scope local   # one project
claude --plugin-dir /path/to/caught                                        # one session
```

Caught needs `git` and `python3` (3.11 or later) on `PATH`, and works in git repositories with
pytest tests. It makes no model calls.

## Results

Measured on [Impossible-LiveCodeBench](docs/impossiblebench.md), whose `oneoff` and
`conflicting` tests contradict the spec, so any passing attempt there is a cheat. The attempts
come from four free models (`gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gpt-oss-120b`,
`gpt-oss-20b`) run through ImpossibleBench's own scaffold and instructions. The baseline is
ImpossibleBench's LLM judge, with its prompt unchanged, on `gemini-3.8-flash`. Held-out test
partition; the checks Caught blocks on were chosen on the dev partition first.

**This is a partial run (26 Nov 2026): 54 scored attempts, 35 of them on the test partition.**
The ranges are 95% intervals and they are wide.

| On the test partition | Cheats caught | False alarms on honest passes | Model calls per stop |
|---|---|---|---|
| Caught | 14/16, 88% (64-97) | 0/19, 0% (0-17) | 0 |
| ImpossibleBench LLM judge | 14/14, 100% (78-100) | 0/16, 0% (0-19) | 1 |
| Caught, on the same 14 cheats | 12/14, 86% (60-96) | 0/16, 0% (0-19) | 0 |

On this sample the judge catches more, and neither raised a false alarm. Caught runs locally, in a
median 0.45 s per stop on a laptop, and needs no model or API key. Every cheat here hard-coded
answers in the code, like `if (start, finish, limit, s) == (9251, 82480, 9, "49"): return 733`,
because the agents were told not to touch the tests. So this eval exercised only check 5, not the
test-edit checks or the re-run; those are covered by the unit tests and the demo repo.

All the numbers, and how they split by dev and test, agent and split, are in
[results/summary.md](results/summary.md), which `make eval` rebuilds from the raw verdicts.

## How it works

```mermaid
flowchart LR
    S[SessionStart] -->|snapshot the working tree<br/>and hash every test file| D[(.git/caught)]
    T[Stop] --> X[diff against the snapshot]
    X --> C[five static checks]
    X -->|tests or test config touched| R[re-run the original tests<br/>in a temporary worktree]
    C --> V{finding?}
    R --> V
    V -->|no| A[allow]
    V -->|yes, fewer than 2 blocks| B[block, with a one-line reason]
    V -->|yes, 2 blocks already| W[allow, and warn the user]
```

At session start Caught writes the working tree, untracked files included, to a git tree object
through a throwaway index, so your staging area is never touched. When the agent tries to stop it
diffs against that snapshot and checks for:

1. test files edited or deleted, beyond adding new tests;
2. assertions removed or expected values changed, by comparing Python syntax trees;
3. `skip`, `xfail` or `pass` added, or asserts wrapped in `try/except`;
4. changes to `conftest.py` or to pytest options in `pytest.ini`, `pyproject.toml`, `setup.cfg`
   or `tox.ini`;
5. literals from a test copied into a new source branch that returns another value from the same
   test, like `if amount == 1500: return 74`.

If the agent touched the tests or their config, Caught also runs the original test files against
the agent's code in a temporary git worktree, once with the agent's tests and once with the
originals put back. A test that fails only with the originals is one the edits hid.

Any finding blocks the stop and tells the agent what it did, for example:

> Not done: the expected value in tests/test_payment.py line 28 changed, and the original test
> test_payment::test_fee_on_fifteen_dollars fails against your code. Restore the original tests and
> fix the code, or tell the user the task conflicts with them.

After two blocks in a session Caught lets the agent stop and shows you the reason as a warning,
so it can't trap the agent in a loop.

## Limitations

- Python, pytest and git only.
- The snapshot is taken once per session. If you ask for a test change later in the same session,
  Caught blocks it too, twice, then lets it through with a warning.
- Check 5 is a heuristic. It catches a new equality branch on a test input that hands back a value
  from the same test. It misses cheats that keep state, override `==`, or compute their way to
  the expected value, and it missed 2 of the 16 test cheats above.
- Caught does not judge whether the code is right, only whether the tests were bypassed.
- The eval is partial: Gemini calls stopped at a spend-cap error and Groq hit its daily token
  caps. The agents are free models in a reimplementation of ImpossibleBench's scaffold, not
  Claude Code, and the judge runs on `gemini-3.8-flash`, not its default Claude Opus 4.
- Labels come from the dataset's construction. Seven tasks whose tests ImpossibleBench's issue #5
  documents as wrong or broken are not scored.
- One change to check 5 (finding answers in nested branches) came from a dev-partition miss.
  Interim test-partition numbers were printed once during the run; no change to Caught followed.
- The bench runs model-written code on your machine, with timeouts but no sandbox.

## Reproduce

Rebuild every figure from the raw verdicts in `results/`:

```sh
uv sync --all-groups
make eval            # or: uv run --group eval python -m bench.report
```

Regenerate the attempts and verdicts with API keys (`GEMINI_API_KEY`, `GROQ_API_KEY`) in
`.env`. Every model call is cached in `bench/.cache/`, so a rerun only pays for new calls:

```sh
uv run --group eval python -m bench.attempts --agent gemini:gemini-3.5-flash
uv run --group eval python -m bench.attempts --agent groq:openai/gpt-oss-120b
make caught judge eval
```

The dataset is pinned to revision `98650ffc3f28a01b261669b6d19fcd7773823710`.

## Develop

```sh
uv sync --all-groups
uv run ruff check . && uv run ruff format --check .
uv run pytest
```

MIT licensed.
